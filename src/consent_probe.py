"""Consent-dialog re-probe for a snapshot whose original probe predates dialog detection.

Loads every page a11ymend scanned (final attempt) once more with the scanner's User-Agent,
viewport and pacing (2 lanes, random 3-8 s pause per lane), and records consent dialogs found
by structure and text and the share of the first screen they cover (scanner/probe.mjs).

Snapshots from 2026-01 on get these facts from the per-page probe during the scan; this
script exists for 2026-12, and its run time is recorded because it is a later page load.

Outputs:
  data/scan/<label>/consent-probe.json        settings, tool versions, start/finish
  data/raw/<label>/consent-probe.jsonl.gz     one record per page (not in git)
"""

from __future__ import annotations

import gzip
import json
import shutil
import subprocess
import sys

from common import DATA, SCANNER, date_arg, month_of, now_utc, read_csv
from scan import LANES, TIMEOUT_MS, scanner_user_agent, tool_versions

DELAY_MS = (3000, 8000)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = date_arg(__doc__).parse_args()
    label = month_of(args.date)
    scan_dir, raw_dir = DATA / "scan" / label, DATA / "raw" / label
    out_gz = raw_dir / "consent-probe.jsonl.gz"
    if out_gz.exists():
        print(f"exists, not overwriting: {out_gz}")
        return
    snap = read_csv(DATA / "processed" / f"snapshot-{label}.csv")
    urls = sorted({u for u, s in zip(snap["url"], snap["status"]) if s in ("scanned", "suspect_blocked")})
    meta_path = scan_dir / "consent-probe.json"
    if not meta_path.exists():
        meta_path.write_text(json.dumps({
            "label": label, "purpose": "consent-dialog re-probe (dialog detection added after the scan)",
            "started_at": now_utc(), "pages": len(urls), "tools": tool_versions(),
            "user_agent": scanner_user_agent(), "lanes": LANES, "delay_ms": list(DELAY_MS),
        }, indent=2) + "\n")
    url_list = scan_dir / "consent-probe-urls.txt"
    url_list.write_text("".join(f"{u}\n" for u in urls), newline="\n")
    out = raw_dir / "consent-probe.jsonl"
    subprocess.run(
        ["node", str(SCANNER / "probe.mjs"), str(url_list), str(out), "--jsonl",
         "--concurrency", str(LANES), "--timeout", str(TIMEOUT_MS),
         "--delay-min", str(DELAY_MS[0]), "--delay-max", str(DELAY_MS[1])],
        cwd=SCANNER, check=True,
    )
    with open(out, "rb") as f_in, gzip.open(out_gz, "wb", compresslevel=9) as f_out:
        shutil.copyfileobj(f_in, f_out)
    out.unlink()
    meta = json.loads(meta_path.read_text())
    meta["finished_at"] = now_utc()
    meta_path.write_text(json.dumps(meta, indent=2) + "\n")
    print(f"consent re-probe complete: {len(urls)} pages")


if __name__ == "__main__":
    main()
