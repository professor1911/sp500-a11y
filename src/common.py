"""Shared paths, dates and write-once helpers.

Every output is named by date (or month) and written once. A re-run finds the
existing file and reuses it instead of overwriting, so a re-run on another date only
ever adds new files.
"""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SCANNER = ROOT / "scanner"
REPORTS = ROOT / "reports"

# Wikipedia asks scripts to send a descriptive User-Agent. Kept generic on purpose.
HTTP_USER_AGENT = "research-script/0.1 (python-requests; S&P 500 constituents)"


def today() -> str:
    return dt.date.today().isoformat()


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def month_of(date: str) -> str:
    """'2026-12-10' -> '2026-12' (snapshot folders are per month)."""
    return dt.date.fromisoformat(date).strftime("%Y-%m")


def date_arg(description: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--date", default=today(), help="snapshot date, YYYY-MM-DD (default: today)")
    return p


def write_csv_once(df: pd.DataFrame, path: Path) -> bool:
    """Write df to path unless the file exists. Returns True if written."""
    if path.exists():
        print(f"exists, not overwriting: {path.relative_to(ROOT)}")
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    df.to_csv(tmp, index=False, lineterminator="\n")
    tmp.replace(path)
    print(f"wrote {path.relative_to(ROOT)} ({len(df)} rows)")
    return True


def write_text_once(text: str, path: Path) -> bool:
    if path.exists():
        print(f"exists, not overwriting: {path.relative_to(ROOT)}")
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    tmp.replace(path)
    print(f"wrote {path.relative_to(ROOT)}")
    return True


def read_csv(path: Path) -> pd.DataFrame:
    """Read our CSVs with everything as text first, so tickers like 'TRUE' or CIKs keep their form."""
    return pd.read_csv(path, dtype=str, keep_default_na=False)
