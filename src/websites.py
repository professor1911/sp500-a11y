"""Step 2: company home pages from yfinance (Ticker.info["website"]).

Outputs, for the universe of --date:
  data/websites/<date>.csv          one row per ticker: raw website, normalised home page, source
  data/websites/<date>-missing.csv  tickers with no usable website, for filling by hand
  data/websites/<date>-yfinance.json  raw yfinance answers (cache; lets an interrupted run resume)

Hand-filled websites go in data/websites/overrides.csv (ticker,website,note). An
override wins over yfinance and is marked source=override. Nothing is guessed.
"""

from __future__ import annotations

import json
import re
import time
from urllib.parse import urlsplit

import pandas as pd
import yfinance as yf

from common import DATA, date_arg, read_csv, write_csv_once

HOST_RE = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
# Hosts that are probably not the company's main home page; flagged for a human look.
ODD_HOST_RE = re.compile(r"^(ir|investor|investors|corporate|about|newsroom)\.|investor")


def yf_symbol(ticker: str) -> str:
    """Wikipedia writes share classes with a dot (BRK.B); Yahoo uses a dash (BRK-B)."""
    return ticker.replace(".", "-")


def normalise_home(raw: str | None) -> str | None:
    """Reduce a website to its home page: https://<host>/ (no path, query, fragment, port, credentials).

    Returns None when the value is not a usable web address.
    """
    if raw is None:
        return None
    s = str(raw).strip()
    if not s or s.lower() in {"nan", "none", "null"}:
        return None
    if not re.match(r"^[a-z][a-z0-9+.-]*://", s, re.I):
        s = "https://" + s.lstrip("/")
    parts = urlsplit(s)
    if parts.scheme.lower() not in {"http", "https"}:
        return None
    host = (parts.hostname or "").lower().rstrip(".")
    if not HOST_RE.match(host):
        return None
    return f"https://{host}/"


def host_note(url: str | None) -> str:
    if not url:
        return ""
    host = urlsplit(url).hostname or ""
    return "check: investor/corporate site" if ODD_HOST_RE.search(host) else ""


def fetch_websites(symbols: list[str], cache: dict[str, str | None], pause: float = 0.4) -> dict[str, str | None]:
    """Fill cache[symbol] = website (or None) for symbols not yet in it. Retries transient errors."""
    for i, sym in enumerate(symbols, 1):
        if sym in cache:
            continue
        for attempt in range(3):
            try:
                info = yf.Ticker(sym).info or {}
                cache[sym] = info.get("website")
                break
            except Exception as err:  # yfinance raises many kinds; retry then record as missing
                wait = 5 * (attempt + 1)
                print(f"  {sym}: {type(err).__name__}: {err} (retry in {wait}s)")
                time.sleep(wait)
        else:
            cache[sym] = None
        if i % 50 == 0:
            print(f"  {i}/{len(symbols)}")
        time.sleep(pause)
    return cache


def load_overrides() -> pd.DataFrame:
    path = DATA / "websites" / "overrides.csv"
    if not path.exists():
        return pd.DataFrame(columns=["ticker", "website", "note"])
    return read_csv(path)


def build_table(universe: pd.DataFrame, raw: dict[str, str | None], overrides: pd.DataFrame) -> pd.DataFrame:
    over = {r.ticker: r.website for r in overrides.itertuples() if str(r.website).strip()}
    rows = []
    for r in universe.itertuples():
        sym = yf_symbol(r.ticker)
        yf_site = raw.get(sym)
        if r.ticker in over:
            site, source = over[r.ticker], "override"
        else:
            site, source = yf_site, "yfinance"
        url = normalise_home(site)
        rows.append(
            {
                "ticker": r.ticker,
                "company_id": r.company_id,
                "yf_symbol": sym,
                "website_raw": "" if yf_site is None else str(yf_site),
                "url": url or "",
                "source": source if url else "",
                "note": host_note(url),
            }
        )
    return pd.DataFrame(rows)


def main() -> None:
    args = date_arg(__doc__).parse_args()
    universe = read_csv(DATA / "universe" / f"{args.date}.csv")
    out = DATA / "websites" / f"{args.date}.csv"
    if out.exists():
        write_csv_once(pd.DataFrame(), out)
        return
    cache_path = DATA / "websites" / f"{args.date}-yfinance.json"
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    symbols = [yf_symbol(t) for t in universe["ticker"]]
    try:
        fetch_websites(symbols, cache)
    finally:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache, indent=1, sort_keys=True))
    table = build_table(universe, cache, load_overrides())
    missing = table[table["url"] == ""].merge(universe[["ticker", "company"]], on="ticker")
    write_csv_once(table, out)
    write_csv_once(
        missing[["ticker", "company", "website_raw"]].assign(website="", note=""),
        DATA / "websites" / f"{args.date}-missing.csv",
    )
    print(f"{(table['url'] != '').sum()}/{len(table)} tickers have a home page; {len(missing)} missing")


if __name__ == "__main__":
    main()
