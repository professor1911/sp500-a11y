"""QA: screenshot a random sample of zero-issue pages, to check they are real zeros
(not consent walls, bot interstitials or near-empty pages).

Output (local only, not in git): data/qa/<label>/zero-screenshots[-r<run>]/
Each run draws a fresh sample: tickers drawn in earlier runs are left out.
  sample.csv            the drawn tickers with their snapshot facts
  <host>-viewport.png   first 1280x800 as loaded by the scanner's browser settings
  <host>-full.png       whole page (capped at 8000 px)
  screenshots.json      load facts at screenshot time
"""

from __future__ import annotations

import random
import subprocess
import sys

import pandas as pd

from common import DATA, SCANNER, date_arg, month_of, read_csv, write_csv_once

SAMPLE_COLS = ["ticker", "company", "gics_sector", "url", "final_url", "total_issues", "needs_review",
               "consent_banner_visible", "consent_dialog_present", "consent_dialog_covers_viewport",
               "probe_element_count", "scan_started_at"]


def zero_issue_sample(snapshot: pd.DataFrame, n: int, seed: str, exclude: set[str] = frozenset()) -> pd.DataFrame:
    """Draw n companies (primary tickers) whose page was scanned with zero detected issues,
    leaving out tickers in `exclude` (drawn in earlier runs)."""
    zeros = snapshot[(snapshot["status"] == "scanned") & (snapshot["total_issues"] == "0")
                     & (snapshot["primary_ticker"] == "True") & ~snapshot["ticker"].isin(exclude)].sort_values("ticker")
    if len(zeros) < n:
        raise ValueError(f"only {len(zeros)} zero-issue pages, asked for {n}")
    picked = random.Random(seed).sample(list(zeros["ticker"]), n)
    return zeros.set_index("ticker").loc[picked].reset_index()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = date_arg(__doc__)
    p.add_argument("--n", type=int, default=5)
    p.add_argument("--run", type=int, default=1, help="run number; each run draws a fresh sample")
    p.add_argument("--seed", help="random seed (default: zero-screenshots-<label>[-r<run>])")
    args = p.parse_args()
    label = month_of(args.date)
    suffix = "" if args.run == 1 else f"-r{args.run}"
    out = DATA / "qa" / label / f"zero-screenshots{suffix}"
    if (out / "screenshots.json").exists():
        print(f"exists, not overwriting: {out}")
        return
    snapshot = read_csv(DATA / "processed" / f"snapshot-{label}.csv")
    earlier = {t for f in (DATA / "qa" / label).glob("zero-screenshots*/sample.csv") for t in read_csv(f)["ticker"]}
    sample = zero_issue_sample(snapshot, args.n, args.seed or f"zero-screenshots-{label}{suffix}", earlier)
    write_csv_once(sample[SAMPLE_COLS], out / "sample.csv")
    urls = out / "urls.txt"
    urls.write_text("".join(f"{u}\n" for u in sample["url"]), newline="\n")
    subprocess.run(["node", str(SCANNER / "screenshot.mjs"), str(urls), str(out)], cwd=SCANNER, check=True)


if __name__ == "__main__":
    main()
