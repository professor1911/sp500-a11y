"""Step 5: flatten raw a11ymend reports into one row per ticker.

Outputs (counts only, no HTML):
  data/processed/snapshot-<label>.csv  one row per ticker; values from the last attempt,
                                       plus attempt1_* columns from the first
  data/processed/attempts-<label>.csv  one row per ticker and attempt (both attempts kept)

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

# Rules reported as their own columns. Fixed list, so runs on different dates keep the same columns.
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
    r"client challenge",
    r"performing security verification",
]
CHALLENGE_RE = re.compile("|".join(CHALLENGE_PATTERNS), re.I)
MIN_ELEMENTS = 30  # a rendered corporate home page has hundreds; fewer suggests a stub or interstitial
SHORT_BODY = 3000  # body-text matches only count on short pages, to avoid hits in long normal copy
MIN_VISIBLE_TEXT = 100  # fewer visible characters at load: content not rendered yet, axe skips hidden content
COVERS_VIEWPORT_SHARE = 0.5  # a consent dialog (with its backdrop) covering at least half of the first screen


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
    if body_len < MIN_VISIBLE_TEXT:
        return f"empty_render:{body_len}"
    return ""


def consent_facts(probe: dict) -> dict:
    """Consent-dialog columns from a probe record that has dialog detection ({} if it does not)."""
    if probe.get("status") != "ok" or "consentDialogViewportShare" not in probe:
        return {}
    share = float(probe["consentDialogViewportShare"])
    return {
        "consent_dialog_present": bool(probe.get("consentDialogs")),
        "consent_dialog_viewport_share": round(share, 3),
        "consent_dialog_covers_viewport": share >= COVERS_VIEWPORT_SHARE,
        "consent_probe_at": probe.get("probedAt", ""),
    }


# second-level labels under two-letter country domains that act as public suffixes (co.in, com.au, ...)
SECOND_LEVEL = {"co", "com", "net", "org", "gov", "ac", "edu", "bank", "or", "ne"}


def registered_domain(url: str) -> str:
    """Approximate registrable domain: 'us.pg.com' -> 'pg.com', 'www.visa.co.in' -> 'visa.co.in'."""
    labels = (urlsplit(url).hostname or "").lower().rstrip(".").split(".")
    if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in SECOND_LEVEL:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def is_cross_domain(url: str, final_url: str) -> bool:
    """True when the page ended up on a different registrable domain (subdomain changes don't count)."""
    return bool(final_url) and registered_domain(url) != registered_domain(final_url)


MIN_RETRY_GAP_MINUTES = 120


def retry_gaps(att: pd.DataFrame) -> pd.Series:
    """Minutes from the end of a page's first attempt to the start of its retry, indexed by URL.
    Raises if any retry started less than MIN_RETRY_GAP_MINUTES after the first attempt."""
    first = att[att["attempt"] == 1].set_index("url")["scan_finished_at"]
    second = att[att["attempt"] == 2].set_index("url")["scan_started_at"]
    gap = (pd.to_datetime(second, utc=True) - pd.to_datetime(first.reindex(second.index), utc=True))
    minutes = (gap.dt.total_seconds() / 60).round().astype("Int64")
    too_soon = minutes[minutes < MIN_RETRY_GAP_MINUTES]
    if len(too_soon):
        raise ValueError(f"retries inside the {MIN_RETRY_GAP_MINUTES}-minute gap: {too_soon.to_dict()}")
    return minutes.rename("retry_gap_minutes")


def blocked_type(page_status: str, error_detail: str, suspect_reason: str) -> str:
    """http_403 / http_429 when the site refused the page, challenge_page when a bot challenge was
    scanned instead of the home page, otherwise none."""
    if page_status == "failed" and error_detail in ("HTTP_403", "HTTP_429"):
        return error_detail.lower()
    if page_status == "scanned" and suspect_reason.startswith(("title:", "body:")):
        return "challenge_page"
    return "none"


# ---------- loading ----------


def load_json_gz(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def page_slug(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def attempt_rows(label: str, n: int, urls: list[str]) -> pd.DataFrame:
    """One row per page of attempt n, from its a11ymend report and probe."""
    raw = DATA / "raw" / label / f"attempt-{n}"
    rows = []
    for url in urls:
        report = load_json_gz(raw / f"{page_slug(url)}.json.gz")
        if len(report["pages"]) != 1 or report["pages"][0]["url"] != url:
            raise ValueError(f"attempt {n}: report for {url} does not contain exactly that page")
        page = report["pages"][0]
        probe_path = raw / f"probe-{page_slug(url)}.json.gz"
        probe = load_json_gz(probe_path) if probe_path.exists() else {"meta": {}, "pages": [{}]}
        pr = probe["pages"][0] or {}
        s = page["summary"]
        err = page.get("error") or {}
        detail = classify_error(err.get("message", "")) if page["status"] == "failed" else ""
        suspect = suspect_blocked_reason(
            pr.get("title", ""), pr.get("bodyTextHead", ""), pr.get("bodyTextLength", 0), pr.get("elementCount", 0)
        ) if pr.get("status") == "ok" else ""
        started = pd.Timestamp(report["scannedAt"])
        rows.append({
            "url": url,
            "attempt": n,
            "page_status": page["status"],
            "final_url": page.get("finalUrl", url if page["status"] != "failed" else ""),
            "error_code": err.get("code", ""),
            "error_detail": detail,
            "suspect_reason": suspect,
            "blocked_type": blocked_type(page["status"], detail, suspect),
            "skipped_reason": page.get("skippedReason", ""),
            "duration_ms": page.get("durationMs"),
            "scan_started_at": started.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "scan_finished_at": (started + pd.Timedelta(milliseconds=report["durationMs"])).strftime("%Y-%m-%dT%H:%M:%SZ"),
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
            "probe_element_count": pr.get("elementCount"),
            "consent_banner_visible": any(c["visible"] for c in pr.get("consent", [])) if pr else None,
            **consent_facts(pr),
        })
    return pd.DataFrame(rows)


COUNT_COLS = ["total_issues", *[f"{i}_issues" for i in IMPACTS], *[f"rule_{r}" for r in TOP_RULES],
              "other_rule_issues", "rules_violated", "needs_review"]


def attempt_status(r: pd.Series) -> str:
    if r["page_status"] == "scanned" and r["suspect_reason"]:
        return "suspect_blocked"
    return r["page_status"]


def load_attempts(label: str) -> tuple[pd.DataFrame, dict]:
    """All attempts, long format. Checks attempt 1 covers exactly the robots-allowed URLs and
    attempt 2 exactly the pages that failed in attempt 1."""
    scan_dir = DATA / "scan" / label
    robots = read_csv(scan_dir / "robots.csv")
    allowed = sorted(robots.loc[robots["robots_status"] == "allowed", "url"])
    metas = {}
    frames = []
    for n in (1, 2):
        meta_path = scan_dir / f"attempt-{n}.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text())
        if "finished_at" not in meta:
            raise SystemExit(f"attempt {n} has not finished")
        ledger = read_csv(scan_dir / f"attempt-{n}-pages.csv")
        urls = list(ledger["url"])
        if len(urls) != len(set(urls)):
            raise ValueError(f"attempt {n}: a page appears twice in the ledger")
        expected = allowed if n == 1 else (scan_dir / "attempt-2-urls.txt").read_text().split()
        if sorted(urls) != sorted(expected):
            raise ValueError(f"attempt {n}: scanned pages differ from the pages it should cover")
        metas[n] = meta
        frames.append(attempt_rows(label, n, urls))
    if 1 not in metas:
        raise SystemExit("attempt 1 has not run")
    att = pd.concat(frames, ignore_index=True)
    failed1 = set(att.loc[(att["attempt"] == 1) & (att["page_status"] == "failed"), "url"])
    if failed1 and 2 not in metas:
        raise SystemExit(f"{len(failed1)} pages failed in attempt 1; run attempt 2 (at least 2 hours later) first")
    att["status"] = att.apply(attempt_status, axis=1)
    return att, metas


CONSENT_COLS = ["consent_dialog_present", "consent_dialog_viewport_share", "consent_dialog_covers_viewport",
                "consent_probe_at"]


def apply_consent_reprobe(att: pd.DataFrame, paths: list[Path]) -> pd.DataFrame:
    """Fill consent-dialog columns from later re-probe passes (snapshot 2026-12), matched by URL.
    Passes are read in order and a page's first successful load is used. The values describe
    the page's last attempt; rows that were not scanned stay blank."""
    for c in CONSENT_COLS:
        if c not in att:
            att[c] = None
    facts: dict[str, dict] = {}
    for path in paths:
        if not path.exists():
            continue
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for r in map(json.loads, f):
                fact = consent_facts(r)
                if r.get("url") and fact and r["url"] not in facts:
                    facts[r["url"]] = fact
    if not facts:
        return att
    last = att.groupby("url")["attempt"].transform("max") == att["attempt"]
    measured = att["status"] == "scanned"  # not suspect_blocked pages: they were not the home page
    for c in CONSENT_COLS:
        att.loc[last & measured, c] = att.loc[last & measured, "url"].map(lambda u, c=c: facts.get(u, {}).get(c))
    return att


def build(label: str, date: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (snapshot: one row per ticker, attempts: one row per ticker and attempt)."""
    scan_dir = DATA / "scan" / label
    targets = read_csv(scan_dir / "targets.csv")
    robots = read_csv(scan_dir / "robots.csv")
    universe = read_csv(DATA / "universe" / f"{date}.csv")
    att, metas = load_attempts(label)
    raw_dir = DATA / "raw" / label
    att = apply_consent_reprobe(att, [raw_dir / "consent-probe.jsonl.gz", raw_dir / "consent-probe-2.jsonl.gz"])
    att.loc[att["status"] != "scanned", CONSENT_COLS] = None  # only measured home pages carry consent facts

    # counts only for pages that were really scanned; blank (not zero) otherwise
    measured = att["status"] == "scanned"
    for c in COUNT_COLS:
        att[c] = pd.to_numeric(att[c]).where(measured).astype("Int64")
    for c in ["duration_ms", "probe_element_count"]:
        att[c] = pd.to_numeric(att[c], errors="coerce").round().astype("Int64")

    per_ticker = targets.merge(
        universe[["ticker", "company", "gics_sector", "gics_sub_industry"]], on="ticker", how="left"
    ).merge(robots[["url", "robots_status"]], on="url", how="left")
    if len(per_ticker) != len(targets):
        raise ValueError("ticker join changed the number of rows")

    attempts = per_ticker[["ticker", "company_id", "url"]].merge(att, on="url", how="inner")
    attempts = attempts.sort_values(["ticker", "attempt"]).reset_index(drop=True)

    last = att.sort_values("attempt").drop_duplicates("url", keep="last")
    first = att[att["attempt"] == 1].set_index("url")
    count = att.groupby("url")["attempt"].max().rename("attempt_count")
    df = per_ticker.merge(last, on="url", how="left").merge(count, left_on="url", right_index=True, how="left")
    if len(df) != len(targets):
        raise ValueError("attempt join changed the number of rows")
    for c in ["status", "blocked_type", "error_detail", "scan_started_at"]:
        df[f"attempt1_{c}"] = df["url"].map(first[c]).fillna("")
    df["attempt_count"] = df["attempt_count"].fillna(0).astype(int)
    gaps = retry_gaps(att)
    df["retry_gap_minutes"] = df["url"].map(gaps).astype("Int64")
    attempts = attempts.assign(retry_gap_minutes=attempts["url"].map(gaps).where(attempts["attempt"] == 2)
                               .astype("Int64"))

    no_url, robots_no = df["url"] == "", df["robots_status"].fillna("") != "allowed"
    df.loc[no_url | robots_no, "status"] = "skipped"
    df["blocked_type"] = df["blocked_type"].fillna("none")
    df["status_code"] = ""
    df.loc[df["page_status"] == "failed", "status_code"] = df["error_code"]
    df.loc[df["page_status"] == "skipped", "status_code"] = "NOT_HTML"
    df.loc[~no_url & robots_no, "status_code"] = "ROBOTS_" + df["robots_status"].fillna("").str.upper()
    df.loc[no_url, "status_code"] = "NO_WEBSITE"
    df["cross_domain_redirect"] = [
        is_cross_domain(u, f) if s in ("scanned", "suspect_blocked") else False
        for u, f, s in zip(df["url"], df["final_url"].fillna(""), df["status"])
    ]
    df["duplicate_url"] = df["url"].ne("") & df.duplicated("url", keep=False)
    df["share_class_duplicate"] = df.duplicated("company_id", keep=False)
    df["primary_ticker"] = ~df.sort_values("ticker").duplicated("company_id").reindex(df.index)
    df["scan_date"] = date
    df["snapshot"] = label
    m1 = metas[1]
    df["playwright_version"] = m1["tools"]["playwright"]
    df["node_version"] = m1["tools"]["node"]
    df["user_agent"] = m1["user_agent"]
    df["viewport"] = "1280x800"

    cols = [
        "ticker", "company_id", "primary_ticker", "company", "gics_sector", "gics_sub_industry",
        "url", "final_url", "cross_domain_redirect", "status", "status_code", "error_detail", "blocked_type",
        "suspect_reason", "robots_status", "attempt_count", "retry_gap_minutes",
        "attempt1_status", "attempt1_blocked_type", "attempt1_error_detail", "attempt1_scan_started_at",
        "duplicate_url", "share_class_duplicate",
        *COUNT_COLS, "consent_banner_visible", *CONSENT_COLS, "probe_element_count",
        "scan_date", "scan_started_at", "scan_finished_at", "duration_ms",
        "a11ymend_version", "axe_version", "playwright_version", "chromium_version", "node_version",
        "rule_tags", "user_agent", "viewport", "snapshot",
    ]
    att_cols = ["ticker", "company_id", "url", "attempt", "retry_gap_minutes", "status", "page_status", "final_url", "error_code",
                "error_detail", "blocked_type", "suspect_reason", *COUNT_COLS, "consent_banner_visible", *CONSENT_COLS,
                "probe_element_count", "scan_started_at", "scan_finished_at", "duration_ms",
                "a11ymend_version", "axe_version", "chromium_version"]
    return df[cols].sort_values("ticker").reset_index(drop=True), attempts[att_cols]


def main() -> None:
    p = date_arg(__doc__)
    p.add_argument("--label", help="snapshot label (default: month of --date; pilot-<date> for a pilot)")
    args = p.parse_args()
    label = args.label or month_of(args.date)
    snapshot, attempts = build(label, args.date)
    write_csv_once(snapshot, DATA / "processed" / f"snapshot-{label}.csv")
    write_csv_once(attempts, DATA / "processed" / f"attempts-{label}.csv")


if __name__ == "__main__":
    main()
