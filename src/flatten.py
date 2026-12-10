"""Step 5: flatten raw a11ymend reports into one row per ticker.

Output: data/processed/snapshot-<label>.csv (counts only, no HTML).

Join rule: a11ymend's v2 report keeps the input URL in pages[].url (after its
own clean-up, which leaves our https://<host>/ form unchanged) and adds
pages[].finalUrl only when the page redirected. Rows are joined on the input
URL, and the script stops if any target is missing or appears twice.
"""

from __future__ import annotations

import gzip
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd

from common import DATA, date_arg, month_of, read_csv, write_csv_once

# Rules reported as their own columns. Fixed list, so monthly snapshots keep the same columns.
TOP_RULES = [
    "image-alt", "color-contrast", "link-name", "label", "button-name", "html-has-lang",
    "html-lang-valid", "document-title", "frame-title", "list", "listitem", "aria-hidden-focus",
    "aria-allowed-attr", "aria-prohibited-attr", "aria-required-attr", "aria-required-children",
    "aria-valid-attr-value", "nested-interactive", "select-name", "svg-img-alt", "role-img-alt",
    "target-size", "input-image-alt", "link-in-text-block",
]
IMPACTS = ["critical", "serious", "moderate", "minor"]

CHALLENGE_PATTERNS = [
    r"just a moment",
    r"access denied",
    r"attention required",
    r"verify(ing)? (that )?you are (a )?human",
    r"are you a robot",
    r"checking (your|if the site connection is secure)",
    r"request unsuccessful",
    r"pardon our interruption",
    r"you have been blocked",
    r"unusual traffic",
    r"enable javascript and cookies to continue",
    r"please wait while we verify",
    r"bot (detection|protection|check)",
]
CHALLENGE_RE = re.compile("|".join(CHALLENGE_PATTERNS), re.I)
MIN_ELEMENTS = 30  # a rendered corporate home page has hundreds; fewer suggests a stub or interstitial
SHORT_BODY = 3000  # body-text matches only count on short pages, to avoid hits in long normal copy


# ---------- classifiers (pure functions, unit-tested) ----------


def classify_error(message: str) -> str:
    """Finer reason for a failed page, from a11ymend's error message."""
    m = message or ""
    if http := re.search(r"HTTP (\d{3})", m):
        return f"HTTP_{http.group(1)}"
    for pattern, reason in [
        (r"Timeout \d+ms exceeded|timed? ?out", "TIMEOUT"),
        (r"ERR_NAME_NOT_RESOLVED", "DNS"),
        (r"ERR_CERT|SSL|ERR_BAD_SSL", "TLS"),
        (r"ERR_TOO_MANY_REDIRECTS", "REDIRECT_LOOP"),
        (r"ERR_CONNECTION|ERR_EMPTY_RESPONSE|ERR_HTTP2|ERR_SOCKET|ERR_ADDRESS_UNREACHABLE|ERR_NETWORK", "CONNECTION"),
        (r"ERR_ABORTED", "ABORTED"),
        (r"security policy blocked", "CSP"),
        (r"axe-core failed|Could not load axe-core", "AXE_ERROR"),
    ]:
        if re.search(pattern, m, re.I):
            return reason
    return "OTHER"


def suspect_blocked_reason(title: str, body_head: str, body_len: int, element_count: int) -> str:
    """Why a scanned page looks like a bot challenge or interstitial rather than the home page ('' if not)."""
    if hit := CHALLENGE_RE.search(title or ""):
        return f"title:{hit.group(0).lower()}"
    if body_len < SHORT_BODY and (hit := CHALLENGE_RE.search(body_head or "")):
        return f"body:{hit.group(0).lower()}"
    if element_count < MIN_ELEMENTS:
        return f"few_elements:{element_count}"
    return ""


def site_key(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host.removeprefix("www.")


def is_cross_domain(url: str, final_url: str) -> bool:
    """True when the page ended up on a different host (www. ignored)."""
    return bool(final_url) and site_key(url) != site_key(final_url)


PROGRESS_RE = re.compile(r"^  ([✓✗!-]) (\S+)  ")
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def finish_times(batch_urls: list[str], log_lines: list[dict]) -> dict[str, str]:
    """Map each URL to the time a11ymend printed its progress line.

    a11ymend prints the first finished page as a path ('/') relative to that
    page's origin and every other page as a full URL. Our URLs all have
    distinct origins, so the one path-labelled line belongs to the only URL
    not printed in full.
    """
    times: dict[str, str] = {}
    path_times = []
    for ev in log_lines:
        m = PROGRESS_RE.match(ANSI_RE.sub("", ev["line"]))
        if not m:
            continue
        label = m.group(2)
        if label.startswith(("http://", "https://")):
            times[label] = ev["t"]
        else:
            path_times.append(ev["t"])
    rest = [u for u in batch_urls if u not in times]
    if len(path_times) == 1 and len(rest) == 1:
        times[rest[0]] = path_times[0]
    return times


# ---------- loading ----------


def load_json_gz(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def load_log(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def page_rows(label: str) -> pd.DataFrame:
    """One row per (batch, page) from every report of the snapshot, with probe facts attached."""
    scan_dir, raw_dir = DATA / "scan" / label, DATA / "raw" / label
    run = json.loads((scan_dir / "run.json").read_text())
    rows = []
    for name in run["batches"] + run["retry_batches"]:
        report = load_json_gz(raw_dir / f"{name}.json.gz")
        batch_urls = (scan_dir / "batches" / f"{name}.txt").read_text().split()
        times = finish_times(batch_urls, load_log(scan_dir / "batches" / f"{name}.log.jsonl"))
        probe_path = raw_dir / f"probe-{name}.json.gz"
        probe = load_json_gz(probe_path) if probe_path.exists() else {"meta": {}, "pages": []}
        probes = {p["url"]: p for p in probe["pages"]}
        for page in report["pages"]:
            url = page["url"]
            pr = probes.get(url, {})
            s = page["summary"]
            row = {
                "url": url,
                "batch": name,
                "attempt": 2 if name.startswith("retry") else 1,
                "page_status": page["status"],
                "final_url": page.get("finalUrl", url) if page["status"] != "failed" else page.get("finalUrl", ""),
                "error_code": (page.get("error") or {}).get("code", ""),
                "error_detail": classify_error((page.get("error") or {}).get("message", ""))
                if page["status"] == "failed" else "",
                "skipped_reason": page.get("skippedReason", ""),
                "duration_ms": page.get("durationMs"),
                "scan_finished_at": times.get(url, ""),
                "batch_started_at": report["scannedAt"],
                "total_issues": s["total"],
                **{f"{i}_issues": s["byImpact"][i] for i in IMPACTS},
                **{f"rule_{r}": s["byRule"].get(r, 0) for r in TOP_RULES},
                "other_rule_issues": sum(v for k, v in s["byRule"].items() if k not in TOP_RULES),
                "rules_violated": len(s["byRule"]),
                "needs_review": len(page["needsReview"]),
                "a11ymend_version": report["tool"]["version"],
                "axe_version": report["tool"]["axeVersion"],
                "rule_tags": ",".join(report["config"]["tags"]),
                "chromium_version": probe["meta"].get("chromiumVersion", ""),
                "probe_status": pr.get("status", ""),
                "probe_http_status": pr.get("httpStatus", ""),
                "probe_element_count": pr.get("elementCount", ""),
                "probe_body_text_length": pr.get("bodyTextLength", ""),
                "consent_banner_visible": any(c["visible"] for c in pr.get("consent", [])),
                "suspect_reason": suspect_blocked_reason(
                    pr.get("title", ""), pr.get("bodyTextHead", ""),
                    pr.get("bodyTextLength", 0), pr.get("elementCount", 0),
                ) if pr.get("status") == "ok" else "",
            }
            rows.append(row)
    return pd.DataFrame(rows)


def final_attempts(pages: pd.DataFrame, batch_urls: dict[str, list[str]]) -> pd.DataFrame:
    """Keep the last attempt per URL and check every input URL appears exactly once per batch."""
    for name, urls in batch_urls.items():
        got = pages.loc[pages["batch"] == name, "url"]
        if sorted(got) != sorted(urls) or got.duplicated().any():
            raise ValueError(f"{name}: report pages do not match the input URL list one-to-one")
    pages = pages.sort_values(["url", "attempt"])
    return pages.drop_duplicates("url", keep="last").assign(
        attempts=pages.groupby("url")["attempt"].transform("max")
    )


def build_snapshot(label: str, date: str) -> pd.DataFrame:
    scan_dir = DATA / "scan" / label
    run = json.loads((scan_dir / "run.json").read_text())
    targets = read_csv(scan_dir / "targets.csv")
    robots = read_csv(scan_dir / "robots.csv")
    universe = read_csv(DATA / "universe" / f"{date}.csv")
    batch_urls = {
        n: (scan_dir / "batches" / f"{n}.txt").read_text().split()
        for n in run["batches"] + run["retry_batches"]
    }
    pages = final_attempts(page_rows(label), batch_urls)

    df = (
        targets.merge(universe[["ticker", "company", "gics_sector", "gics_sub_industry"]], on="ticker", how="left")
        .merge(robots[["url", "robots_status", "robots_detail"]], on="url", how="left")
        .merge(pages, on="url", how="left")
    )
    if len(df) != len(targets):
        raise ValueError("join changed the number of rows")
    scanned_urls = set(pages["url"])
    allowed = set(robots.loc[robots["robots_status"] == "allowed", "url"])
    if allowed != scanned_urls:
        raise ValueError(f"robots-allowed URLs and scanned URLs differ: {sorted(allowed ^ scanned_urls)[:5]}")

    def status(r: pd.Series) -> str:
        if not r["url"]:
            return "skipped"
        if r["robots_status"] != "allowed":
            return "skipped"
        if r["page_status"] == "scanned" and r["suspect_reason"]:
            return "suspect_blocked"
        return r["page_status"]

    def reason(r: pd.Series) -> str:
        if not r["url"]:
            return "NO_WEBSITE"
        if r["robots_status"] != "allowed":
            return f"ROBOTS_{str(r['robots_status']).upper()}"
        if r["page_status"] == "failed":
            return r["error_code"]
        if r["page_status"] == "skipped":
            return "NOT_HTML"
        return ""

    df["status"] = df.apply(status, axis=1)
    df["status_code"] = df.apply(reason, axis=1)
    df["cross_domain_redirect"] = [
        is_cross_domain(u, f) if s in ("scanned", "suspect_blocked") else False
        for u, f, s in zip(df["url"], df["final_url"].fillna(""), df["status"])
    ]
    df["duplicate_url"] = df["url"].ne("") & df.duplicated("url", keep=False)
    df["share_class_duplicate"] = df.duplicated("company_id", keep=False)
    df["primary_ticker"] = ~df.sort_values("ticker").duplicated("company_id").reindex(df.index)
    started = pd.to_datetime(df["scan_finished_at"], utc=True, errors="coerce") - pd.to_timedelta(
        pd.to_numeric(df["duration_ms"], errors="coerce"), unit="ms"
    )
    finished = pd.to_datetime(df["scan_finished_at"], utc=True, errors="coerce")
    df["scan_started_at"] = started.dt.strftime("%Y-%m-%dT%H:%M:%SZ").fillna("")
    df["scan_finished_at"] = finished.dt.strftime("%Y-%m-%dT%H:%M:%SZ").fillna("")
    for c in ["attempts", "duration_ms", "probe_element_count"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").round().astype("Int64")
    df["scan_date"] = date
    df["snapshot"] = label
    df["playwright_version"] = run["tools"]["playwright"]
    df["node_version"] = run["tools"]["node"]
    df["user_agent"] = run["user_agent"]
    df["viewport"] = "1280x800"

    count_cols = ["total_issues", *[f"{i}_issues" for i in IMPACTS], *[f"rule_{r}" for r in TOP_RULES],
                  "other_rule_issues", "rules_violated", "needs_review"]
    measured = df["status"] == "scanned"
    for c in count_cols:  # counts only for pages that were really scanned; blank otherwise (not zero)
        df[c] = pd.to_numeric(df[c], errors="coerce").where(measured).astype("Int64")

    cols = [
        "ticker", "company_id", "primary_ticker", "company", "gics_sector", "gics_sub_industry",
        "url", "final_url", "cross_domain_redirect", "status", "status_code", "error_detail",
        "suspect_reason", "robots_status", "attempts", "duplicate_url", "share_class_duplicate",
        *count_cols, "consent_banner_visible", "probe_element_count",
        "scan_date", "scan_started_at", "scan_finished_at", "duration_ms", "batch",
        "a11ymend_version", "axe_version", "playwright_version", "chromium_version", "node_version",
        "rule_tags", "user_agent", "viewport", "snapshot",
    ]
    return df[cols].sort_values("ticker").reset_index(drop=True)


def main() -> None:
    p = date_arg(__doc__)
    p.add_argument("--label", help="snapshot label (default: month of --date; pilot-<date> for a pilot)")
    args = p.parse_args()
    label = args.label or month_of(args.date)
    df = build_snapshot(label, args.date)
    write_csv_once(df, DATA / "processed" / f"snapshot-{label}.csv")


if __name__ == "__main__":
    main()
