"""Step 4: scan every home page with the pinned a11ymend, in batches of at most 100.

For snapshot <label> (the month, e.g. 2026-12; or pilot-<date>):
  data/scan/<label>/targets.csv      input URL -> ticker map (one row per ticker; share classes share a URL)
  data/scan/<label>/robots.csv       robots.txt decision per URL (checked with a11ymend's User-Agent token)
  data/scan/<label>/batches/*.txt    the URL list given to a11ymend --urls
  data/scan/<label>/batches/*.log.jsonl  a11ymend's progress lines, each with the time it arrived
  data/scan/<label>/run.json         scan settings and tool versions
  data/raw/<label>/<batch>.json.gz   a11ymend's raw v2 JSON report (contains HTML snippets: kept out of git)
  data/raw/<label>/probe-<batch>.json.gz  page probe for the bot/consent heuristics (kept out of git)

Main batches run first; every URL that failed gets one more try in retry batches.
Finished batches are never re-run, so the script can be restarted after an interruption.
"""

from __future__ import annotations

import gzip
import json
import random
import re
import shutil
import os
import subprocess
import sys
from pathlib import Path
from urllib import robotparser
from urllib.parse import urljoin

import pandas as pd
import requests

from common import DATA, SCANNER, date_arg, month_of, now_utc, read_csv, write_csv_once

A11YMEND_BIN = SCANNER / "node_modules" / "a11ymend" / "dist" / "bin.js"
PROBE = SCANNER / "probe.mjs"
BATCH_SIZE = 100  # a11ymend's hard limit is 200; smaller batches lose less if one is interrupted
CONCURRENCY = 4
TIMEOUT_MS = 45_000
SCAN_FLAGS = ["--concurrency", str(CONCURRENCY), "--fail-on", "none", "--timeout", str(TIMEOUT_MS)]
ROBOTS_TOKEN = "a11ymend"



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
    5xx or no answer: treated as "unreachable" (RFC 9309: assume complete disallow).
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
            return r.status_code, r.text[:512 * 1024], ""
        except requests.RequestException as err:
            last_error = f"{type(err).__name__}"
    return None, None, last_error


def check_robots(urls: list[str], user_agent: str) -> pd.DataFrame:
    rows = []
    for i, url in enumerate(urls, 1):
        status, text, err = fetch_robots(url, user_agent)
        decision, detail = robots_decision(status, text, url)
        rows.append(
            {
                "url": url,
                "robots_status": decision,
                "robots_detail": detail + (f" ({err})" if err else ""),
                "robots_http": "" if status is None else str(status),
                "robots_checked_at": now_utc(),
            }
        )
        if i % 50 == 0:
            print(f"  robots {i}/{len(urls)}")
    return pd.DataFrame(rows)


# ---------- running a11ymend ----------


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


def make_batches(urls: list[str], seed: str, size: int = BATCH_SIZE) -> list[list[str]]:
    """Shuffle with a fixed seed so scan time is not tied to alphabetical order or sector."""
    order = sorted(urls)
    random.Random(seed).shuffle(order)
    return [order[i:i + size] for i in range(0, len(order), size)]


def gzip_file(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    with open(src, "rb") as f_in, gzip.open(tmp, "wb", compresslevel=9) as f_out:
        shutil.copyfileobj(f_in, f_out)
    tmp.replace(dest)
    src.unlink()


def run_logged(cmd: list[str], log_path: Path, cwd: Path | None = None) -> int:
    """Run cmd, echo its output, and save each line with the time it arrived."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = log_path.with_suffix(log_path.suffix + ".tmp")
    env = {**os.environ, "NO_COLOR": "1"}  # picocolors colours output on Windows even into a pipe
    with subprocess.Popen(
        cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace"
    ) as proc, open(tmp, "w", encoding="utf-8", newline="\n") as log:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.rstrip("\r\n")
            log.write(json.dumps({"t": now_utc(), "line": line}) + "\n")
            log.flush()
            if line.strip():
                print(f"    {line}")
        code = proc.wait()
    tmp.replace(log_path)
    return code


def run_batch(name: str, urls: list[str], scan_dir: Path, raw_dir: Path) -> None:
    """Scan one batch with a11ymend, then probe the pages it scanned. Skips work already done."""
    report_gz = raw_dir / f"{name}.json.gz"
    probe_gz = raw_dir / f"probe-{name}.json.gz"
    list_path = scan_dir / "batches" / f"{name}.txt"
    list_path.parent.mkdir(parents=True, exist_ok=True)
    if list_path.exists() and list_path.read_text().split() != urls:
        raise SystemExit(f"{list_path} exists with a different URL list; refusing to mix batches")
    list_path.write_text("\n".join(urls) + "\n", newline="\n")

    if not report_gz.exists():
        print(f"  {name}: scanning {len(urls)} pages")
        report = raw_dir / f"{name}.json"
        raw_dir.mkdir(parents=True, exist_ok=True)
        code = run_logged(
            ["node", str(A11YMEND_BIN), "scan", "--urls", str(list_path), *SCAN_FLAGS, "--output", str(report)],
            scan_dir / "batches" / f"{name}.log.jsonl",
        )
        if not report.exists():
            raise SystemExit(f"{name}: a11ymend exited with {code} and wrote no report")
        gzip_file(report, report_gz)
    else:
        print(f"  {name}: report exists, not re-scanning")

    if not probe_gz.exists():
        scanned = [p["url"] for p in read_report(report_gz)["pages"] if p["status"] == "scanned"]
        if scanned:
            probe_list = scan_dir / "batches" / f"probe-{name}.txt"
            probe_list.write_text("\n".join(scanned) + "\n", newline="\n")
            probe_json = raw_dir / f"probe-{name}.json"
            print(f"  {name}: probing {len(scanned)} scanned pages")
            run_logged(
                ["node", str(PROBE), str(probe_list), str(probe_json),
                 "--concurrency", str(CONCURRENCY), "--timeout", str(TIMEOUT_MS)],
                scan_dir / "batches" / f"probe-{name}.log.jsonl",
                cwd=SCANNER,
            )
            gzip_file(probe_json, probe_gz)


def read_report(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def failed_urls(raw_dir: Path, names: list[str]) -> list[str]:
    out = []
    for name in names:
        out += [p["url"] for p in read_report(raw_dir / f"{name}.json.gz")["pages"] if p["status"] == "failed"]
    return out


# ---------- main ----------


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # a11ymend prints check marks
    p = date_arg(__doc__)
    p.add_argument("--tickers", help="comma-separated tickers for a pilot run (snapshot label pilot-<date>)")
    args = p.parse_args()
    label = f"pilot-{args.date}" if args.tickers else month_of(args.date)
    scan_dir, raw_dir = DATA / "scan" / label, DATA / "raw" / label

    universe = read_csv(DATA / "universe" / f"{args.date}.csv")
    websites = read_csv(DATA / "websites" / f"{args.date}.csv")
    if args.tickers:
        wanted = [t.strip() for t in args.tickers.split(",")]
        universe = universe[universe["ticker"].isin(wanted)]
        if len(universe) != len(wanted):
            raise SystemExit("some pilot tickers are not in the universe")

    user_agent = scanner_user_agent()
    run_path = scan_dir / "run.json"
    if not run_path.exists():
        scan_dir.mkdir(parents=True, exist_ok=True)
        run_path.write_text(json.dumps({
            "label": label, "date": args.date, "started_at": now_utc(),
            "tools": tool_versions(), "user_agent": user_agent,
            "a11ymend_flags": SCAN_FLAGS, "batch_size": BATCH_SIZE,
            "rules": "a11ymend default: wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa (not --strict)",
            "viewport": "1280x800 (a11ymend default)",
        }, indent=2) + "\n")

    targets = build_targets(universe, websites)
    write_csv_once(targets, scan_dir / "targets.csv")
    targets = read_csv(scan_dir / "targets.csv")
    urls = sorted({u for u in targets["url"] if u})

    robots_path = scan_dir / "robots.csv"
    if not robots_path.exists():
        print(f"checking robots.txt for {len(urls)} sites")
        write_csv_once(check_robots(urls, user_agent), robots_path)
    robots = read_csv(robots_path)
    allowed = sorted(robots.loc[robots["robots_status"] == "allowed", "url"])
    print(f"{len(allowed)}/{len(urls)} home pages allowed by robots.txt")

    batches = make_batches(allowed, seed=label)
    names = [f"batch-{i:03d}" for i in range(1, len(batches) + 1)]
    for name, batch in zip(names, batches):
        run_batch(name, batch, scan_dir, raw_dir)

    retry_names = sorted(p.name.removesuffix(".txt") for p in (scan_dir / "batches").glob("retry-*.txt"))
    if not retry_names:
        to_retry = sorted(failed_urls(raw_dir, names))
        retry_batches = [to_retry[i:i + BATCH_SIZE] for i in range(0, len(to_retry), BATCH_SIZE)]
        retry_names = [f"retry-{i:03d}" for i in range(1, len(retry_batches) + 1)]
        print(f"retrying {len(to_retry)} failed pages once")
    else:
        retry_batches = [(scan_dir / "batches" / f"{n}.txt").read_text().split() for n in retry_names]
    for name, batch in zip(retry_names, retry_batches):
        run_batch(name, batch, scan_dir, raw_dir)

    run = json.loads(run_path.read_text())
    if "finished_at" not in run:
        run["finished_at"] = now_utc()
        run["batches"], run["retry_batches"] = names, retry_names
        run_path.write_text(json.dumps(run, indent=2) + "\n")
    print(f"scan complete: {label}")


if __name__ == "__main__":
    main()
