"""Step 1: S&P 500 constituents from Wikipedia's "List of S&P 500 companies".

Output: data/universe/<retrieval-date>.csv
"""

from __future__ import annotations

from io import StringIO

import pandas as pd
import requests

from common import DATA, HTTP_USER_AGENT, date_arg, now_utc, today, write_csv_once

WIKI_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"

COLUMNS = {
    "Symbol": "ticker",
    "Security": "company",
    "GICS Sector": "gics_sector",
    "GICS Sub-Industry": "gics_sub_industry",
    "CIK": "cik",
}


def fetch_html(url: str = WIKI_URL) -> str:
    r = requests.get(url, headers={"User-Agent": HTTP_USER_AGENT}, timeout=30)
    r.raise_for_status()
    return r.text


def parse_constituents(html: str) -> pd.DataFrame:
    """Parse the constituents table (id="constituents") into tidy columns.

    company_id is the SEC CIK, zero-padded: share classes of one company
    (GOOG/GOOGL, FOX/FOXA, NWS/NWSA) share it.
    """
    table = pd.read_html(StringIO(html), attrs={"id": "constituents"})[0]
    missing = set(COLUMNS) - set(table.columns)
    if missing:
        raise ValueError(f"constituents table is missing columns: {sorted(missing)}")
    df = table[list(COLUMNS)].rename(columns=COLUMNS)
    for col in df.columns:
        df[col] = df[col].astype(str).str.strip()
    df["cik"] = df["cik"].str.replace(r"\.0$", "", regex=True).str.zfill(10)
    df["company_id"] = "cik-" + df["cik"]
    if df["ticker"].duplicated().any():
        raise ValueError(f"duplicate tickers: {df.loc[df['ticker'].duplicated(), 'ticker'].tolist()}")
    return df.sort_values("ticker").reset_index(drop=True)


def main() -> None:
    args = date_arg(__doc__).parse_args()
    if args.date != today():
        raise SystemExit("The universe can only be retrieved for today's date (Wikipedia shows the current list).")
    out = DATA / "universe" / f"{args.date}.csv"
    if out.exists():
        write_csv_once(pd.DataFrame(), out)  # prints the "exists" note
        return
    df = parse_constituents(fetch_html())
    if not 495 <= len(df) <= 510:
        raise SystemExit(f"unexpected number of constituents: {len(df)}")
    df["source_url"] = WIKI_URL
    df["retrieved_at"] = now_utc()
    write_csv_once(df, out)


if __name__ == "__main__":
    main()
