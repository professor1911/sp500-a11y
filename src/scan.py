"""Step 4: scan every home page with the pinned a11ymend, slowly, in two attempts.

Attempt 1 (scan date): every home page that robots.txt allows.
Attempt 2:             every page that failed in attempt 1 (HTTP 403/429 and all other
                       failures), once, and never less than 2 hours after that page's first
                       attempt finished. Both attempts are kept.

Pacing: one a11ymend run per page, two lanes in parallel (so at most two sites are loaded at
the same time), and a random pause of 3-8 s after every page load in each lane. a11ymend has
no delay option, so pacing is done here; a11ymend itself runs unmodified.

For snapshot <label> (month, e.g. 2026-12; or pilot-<date>):
  data/scan/<label>/targets.csv          input URL -> ticker map (share classes share a URL)
  data/scan/<label>/robots.csv           robots.txt decision per URL (a11ymend's User-Agent token)
  data/scan/<label>/attempt-<n>.json     settings, tool versions, start/finish of the attempt
  data/scan/<label>/attempt-<n>-pages.csv  ledger: one row per page (order, lane, times, exit codes)
  data/raw/<label>/attempt-<n>/<host>.json.gz        raw a11ymend v2 report (HTML snippets: not in git)
  data/raw/<label>/attempt-<n>/probe-<host>.json.gz  page probe for the bot/consent heuristics

A page whose report exists is never scanned again, so an interrupted attempt can be resumed.
"""

from __future__ import annotations

import csv
import datetime as dt
import gzip
import json
import os
import queue
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib import robotparser
from urllib.parse import urljoin, urlsplit

import pandas as pd
import requests

from common import DATA, SCANNER, date_arg, month_of, now_utc, read_csv, today, write_csv_once

A11YMEND_BIN = SCANNER / "node_modules" / "a11ymend" / "dist" / "bin.js"
PROBE = SCANNER / "probe.mjs"
LANES = 2
DELAY_RANGE_S = (3.0, 8.0)
TIMEOUT_MS = 45_000
SCAN_FLAGS = ["--fail-on", "none", "--timeout", str(TIMEOUT_MS)]
ROBOTS_TOKEN = "a11ymend"
MIN_RETRY_GAP = dt.timedelta(hours=2)
LEDGER_FIELDS = ["order", "url", "lane", "started_at", "finished_at", "scan_exit", "probe_exit", "delay_s"]


# ---------- targets and robots.txt ----------


def build_targets(universe: pd.DataFrame, websites: pd.DataFrame) -> pd.DataFrame:
    t = universe[["ticker", "company_id"]].merge(websites[["ticker", "url"]], on="ticker", how="left")
    t["url"] = t["url"].fillna("")
    if len(t) != len(universe):
        raise ValueError("ticker join between universe and websites is not one-to-one")
    return t


def robots_decision(status: int | None, text: str | None, url: str, token: str = ROBOTS_TOKEN) -> tuple[str, str]:
    """Decide whether `url` may be fetched, following RFC 9309.

    2xx: obey the rules. 4xx: no usable robots.txt, so allowed.
    5xx or no answer: "unreachable" (RFC 9309: assume complete disallow).
    """
    if status is None:
        return "unreachable", "no response"
    if 200 <= status < 300:
        rp = robotparser.RobotFileParser()
        rp.parse((text or "").splitlines())
        return ("allowed", "rules allow") if rp.can_fetch(token, url) else ("disallowed", "rules disallow")
    if 400 <= status < 500:
        return "allowed", f"no robots.txt (HTTP {status})"
    return "unreachable", f"HTTP {status}"


def fetch_robots(url: str, user_agent: str) -> tuple[int | None, str | None, str]:
    robots_url = urljoin(url, "/robots.txt")
    last_error = ""
    for _ in range(2):
        try:
            r = requests.get(robots_url, headers={"User-Agent": user_agent}, timeout=15)
            return r.status_code, r.text[: 512 * 1024], ""
        except requests.RequestException as err:
            last_error = type(err).__name__
    return None, None, last_error


def check_robots(urls: list[str], user_agent: str) -> pd.DataFrame:
    rows = []
    for i, url in enumerate(urls, 1):
        status, text, err = fetch_robots(url, user_agent)
        decision, detail = robots_decision(status, text, url)
        rows.append({
            "url": url,
            "robots_status": decision,
            "robots_detail": detail + (f" ({err})" if err else ""),
            "robots_http": "" if status is None else str(status),
            "robots_checked_at": now_utc(),
        })
        if i % 50 == 0:
            print(f"  robots {i}/{len(urls)}")
    return pd.DataFrame(rows)


# ---------- tools ----------


def scanner_user_agent() -> str:
    out = subprocess.run(
        ["node", "--input-type=module", "-e", "import {USER_AGENT} from '@a11ymend/core'; console.log(USER_AGENT)"],
        cwd=SCANNER, capture_output=True, text=True, check=True,
    )
    return out.stdout.strip()


def tool_versions() -> dict[str, str]:
    def pkg(name: str) -> str:
        return json.loads((SCANNER / "node_modules" / name / "package.json").read_text())["version"]

    node = subprocess.run(["node", "--version"], capture_output=True, text=True, check=True).stdout.strip()
    return {
        "a11ymend": pkg("a11ymend"),
        "a11ymend_core": pkg("@a11ymend/core"),
        "axe_core": pkg("axe-core"),
        "playwright": pkg("playwright"),
        "node": node,
    }


# ---------- pure helpers (unit-tested) ----------


def page_slug(url: str) -> str:
    """File name for a home page: its host (unique per URL, since URLs are https://<host>/)."""
    return (urlsplit(url).hostname or "").lower()


def scan_order(urls: list[str], seed: str) -> list[str]:
    """Shuffle with a fixed seed so scan time is not tied to alphabetical order or sector."""
    order = sorted(urls)
    random.Random(seed).shuffle(order)
    return order


def retry_eligible(report_status: str) -> bool:
    """Attempt 2 covers every page a11ymend could not scan in attempt 1."""
    return report_status == "failed"


def retry_not_before(first_finished: str, gap: dt.timedelta = MIN_RETRY_GAP) -> dt.datetime:
    """Earliest time a page may be retried: its first attempt's finish time plus the gap."""
    return dt.datetime.fromisoformat(first_finished) + gap


def check_retry_gap(not_before: dict[str, dt.datetime], now: dt.datetime) -> None:
    """Refuse to start attempt 2 while any page is still inside its gap."""
    if not_before and now < max(not_before.values()):
        latest = max(not_before.values()).astimezone()
        raise SystemExit(f"Attempt 2 can start at {latest:%Y-%m-%d %H:%M %Z} at the earliest "
                         f"({MIN_RETRY_GAP} after the last failed page's first attempt).")


# ---------- running ----------


def gzip_file(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    with open(src, "rb") as f_in, gzip.open(tmp, "wb", compresslevel=9) as f_out:
        shutil.copyfileobj(f_in, f_out)
    tmp.replace(dest)
    src.unlink()


def read_report(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def run_quiet(cmd: list[str], cwd: Path | None = None) -> int:
    env = {**os.environ, "NO_COLOR": "1"}  # picocolors colours output on Windows even into a pipe
    out = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return out.returncode


def scan_one(url: str, out_dir: Path) -> tuple[int, int]:
    """Scan one page with a11ymend, then probe it. Returns (scan exit code, probe exit code)."""
    slug = page_slug(url)
    report_gz, probe_gz = out_dir / f"{slug}.json.gz", out_dir / f"probe-{slug}.json.gz"
    with tempfile.TemporaryDirectory(prefix="a11y-") as tmp:
        report = Path(tmp) / f"{slug}.json"
        scan_exit = run_quiet(["node", str(A11YMEND_BIN), "scan", url, *SCAN_FLAGS, "--output", str(report)])
        if not report.exists():
            raise RuntimeError(f"a11ymend exited with {scan_exit} and wrote no report for {url}")
        gzip_file(report, report_gz)
        probe_exit = -1
        if read_report(report_gz)["pages"][0]["status"] == "scanned":
            time.sleep(random.uniform(*DELAY_RANGE_S))
            urls_file, probe = Path(tmp) / "url.txt", Path(tmp) / f"probe-{slug}.json"
            urls_file.write_text(url + "\n")
            probe_exit = run_quiet(
                ["node", str(PROBE), str(urls_file), str(probe), "--concurrency", "1", "--timeout", str(TIMEOUT_MS)],
                cwd=SCANNER,
            )
            if probe.exists():
                gzip_file(probe, probe_gz)
    return scan_exit, probe_exit


def run_attempt(n: int, urls: list[str], label: str, scan_dir: Path, raw_dir: Path,
                not_before: dict[str, dt.datetime] | None = None) -> None:
    out_dir = raw_dir / f"attempt-{n}"
    out_dir.mkdir(parents=True, exist_ok=True)
    ledger_path = scan_dir / f"attempt-{n}-pages.csv"
    new_ledger = not ledger_path.exists()
    todo = [(i, u) for i, u in enumerate(urls, 1) if not (out_dir / f"{page_slug(u)}.json.gz").exists()]
    print(f"attempt {n}: {len(urls)} pages, {len(urls) - len(todo)} already done, {len(todo)} to scan")

    jobs: queue.Queue[tuple[int, str]] = queue.Queue()
    for job in todo:
        jobs.put(job)
    lock = threading.Lock()
    done = [0]

    with open(ledger_path, "a", newline="", encoding="utf-8") as fh:
        ledger = csv.DictWriter(fh, fieldnames=LEDGER_FIELDS, lineterminator="\n")
        if new_ledger:
            ledger.writeheader()

        def lane(k: int) -> None:
            while True:
                try:
                    order, url = jobs.get_nowait()
                except queue.Empty:
                    return
                if not_before and url in not_before:  # per-page guard: never retry inside the gap
                    wait = (not_before[url] - dt.datetime.now(dt.timezone.utc)).total_seconds()
                    if wait > 0:
                        time.sleep(wait)
                started = now_utc()
                scan_exit, probe_exit = scan_one(url, out_dir)
                delay = round(random.uniform(*DELAY_RANGE_S), 1)
                with lock:
                    ledger.writerow({"order": order, "url": url, "lane": k, "started_at": started,
                                     "finished_at": now_utc(), "scan_exit": scan_exit,
                                     "probe_exit": probe_exit, "delay_s": delay})
                    fh.flush()
                    done[0] += 1
                    status = read_report(out_dir / f"{page_slug(url)}.json.gz")["pages"][0]["status"]
                    print(f"  [{done[0]}/{len(todo)}] lane {k} {status:8} {url}", flush=True)
                time.sleep(delay)

        threads = [threading.Thread(target=lane, args=(k,), daemon=True) for k in range(1, LANES + 1)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()


def attempt_meta_path(scan_dir: Path, n: int) -> Path:
    return scan_dir / f"attempt-{n}.json"


def start_meta(path: Path, n: int, label: str, date: str, user_agent: str, n_pages: int) -> dict:
    if path.exists():
        return json.loads(path.read_text())
    meta = {
        "label": label, "attempt": n, "snapshot_date": date, "run_date": today(), "started_at": now_utc(),
        "tools": tool_versions(), "user_agent": user_agent, "a11ymend_flags": SCAN_FLAGS,
        "pacing": {"lanes": LANES, "delay_s": list(DELAY_RANGE_S), "a11ymend_runs": "one per page"},
        "rules": "a11ymend default: wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa (not --strict)",
        "viewport": "1280x800 (a11ymend default)", "pages": n_pages,
        **({"min_retry_gap_minutes": int(MIN_RETRY_GAP.total_seconds() // 60)} if n == 2 else {}),
    }
    path.write_text(json.dumps(meta, indent=2) + "\n")
    return meta


def finish_meta(path: Path) -> None:
    meta = json.loads(path.read_text())
    if "finished_at" not in meta:
        meta["finished_at"] = now_utc()
        path.write_text(json.dumps(meta, indent=2) + "\n")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = date_arg(__doc__)
    p.add_argument("--attempt", type=int, choices=[1, 2], default=1)
    p.add_argument("--tickers", help="comma-separated tickers for a pilot run (snapshot label pilot-<date>)")
    args = p.parse_args()
    label = f"pilot-{args.date}" if args.tickers else month_of(args.date)
    scan_dir, raw_dir = DATA / "scan" / label, DATA / "raw" / label
    scan_dir.mkdir(parents=True, exist_ok=True)
    user_agent = scanner_user_agent()
    not_before: dict[str, dt.datetime] = {}

    if args.attempt == 1:
        if args.date != today():
            raise SystemExit("Attempt 1 runs on the snapshot date (market data is taken the same day).")
        universe = read_csv(DATA / "universe" / f"{args.date}.csv")
        websites = read_csv(DATA / "websites" / f"{args.date}.csv")
        if args.tickers:
            wanted = [t.strip() for t in args.tickers.split(",")]
            universe = universe[universe["ticker"].isin(wanted)]
            if len(universe) != len(wanted):
                raise SystemExit("some pilot tickers are not in the universe")
        write_csv_once(build_targets(universe, websites), scan_dir / "targets.csv")
        targets = read_csv(scan_dir / "targets.csv")
        urls = sorted({u for u in targets["url"] if u})
        robots_path = scan_dir / "robots.csv"
        if not robots_path.exists():
            print(f"checking robots.txt for {len(urls)} sites")
            write_csv_once(check_robots(urls, user_agent), robots_path)
        robots = read_csv(robots_path)
        allowed = sorted(robots.loc[robots["robots_status"] == "allowed", "url"])
        print(f"{len(allowed)}/{len(urls)} home pages allowed by robots.txt")
        order = scan_order(allowed, seed=label)
    else:
        first = attempt_meta_path(scan_dir, 1)
        if not first.exists() or "finished_at" not in json.loads(first.read_text()):
            raise SystemExit("Attempt 1 has not finished.")
        list_path = scan_dir / "attempt-2-urls.txt"
        if not list_path.exists():
            out1 = raw_dir / "attempt-1"
            failed = [u for u in read_csv(scan_dir / "attempt-1-pages.csv").sort_values(
                "order", key=lambda s: s.astype(int))["url"]
                if retry_eligible(read_report(out1 / f"{page_slug(u)}.json.gz")["pages"][0]["status"])]
            list_path.write_text("".join(f"{u}\n" for u in failed), newline="\n")
        order = list_path.read_text().split()
        ledger1 = read_csv(scan_dir / "attempt-1-pages.csv").set_index("url")
        not_before = {u: retry_not_before(ledger1.loc[u, "finished_at"]) for u in order}
        check_retry_gap(not_before, dt.datetime.now(dt.timezone.utc))

    meta_path = attempt_meta_path(scan_dir, args.attempt)
    start_meta(meta_path, args.attempt, label, args.date, user_agent, len(order))
    run_attempt(args.attempt, order, label, scan_dir, raw_dir, not_before)
    finish_meta(meta_path)
    print(f"attempt {args.attempt} complete: {label}")


if __name__ == "__main__":
    main()
