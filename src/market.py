"""Step 3: market-data controls as of the scan date (yfinance). Not a backtest.

Output: data/market/<date>.csv
  market_cap   Yahoo's marketCap from Ticker.info, retrieved on <date> (current value only: run on the scan date)
  return_1y    adjusted close on the last trading day on or before <date>, divided by the adjusted close
               on the last trading day on or before <date> minus one year, minus 1
"""

from __future__ import annotations

import datetime as dt
import time

import pandas as pd
import yfinance as yf

from common import DATA, date_arg, now_utc, read_csv, today, write_csv_once
from websites import yf_symbol


def one_year_return(close: pd.Series, as_of: dt.date) -> tuple[float | None, str, str]:
    """(return, start date used, end date used) from a daily adjusted-close series."""
    close = close.dropna()
    close.index = pd.to_datetime(close.index).tz_localize(None).normalize()
    end = close[close.index <= pd.Timestamp(as_of)]
    start = close[close.index <= pd.Timestamp(as_of) - pd.DateOffset(years=1)]
    if end.empty or start.empty:
        return None, "", ""
    # a start price more than a week before the target date means the series has a gap or begins later
    if pd.Timestamp(as_of) - pd.DateOffset(years=1) - start.index[-1] > pd.Timedelta(days=7):
        return None, "", ""
    return float(end.iloc[-1] / start.iloc[-1] - 1), start.index[-1].date().isoformat(), end.index[-1].date().isoformat()


def fetch_prices(symbols: list[str], as_of: dt.date) -> pd.DataFrame:
    data = yf.download(
        symbols,
        start=(as_of - dt.timedelta(days=380)).isoformat(),
        end=(as_of + dt.timedelta(days=1)).isoformat(),
        auto_adjust=True,
        progress=False,
        group_by="column",
        threads=True,
    )
    closes = data["Close"]
    # the bulk download occasionally drops a symbol; fetch any empty series again on its own
    for sym in [s for s in symbols if s not in closes or closes[s].dropna().empty]:
        single = yf.download(sym, start=(as_of - dt.timedelta(days=380)).isoformat(),
                             end=(as_of + dt.timedelta(days=1)).isoformat(), auto_adjust=True, progress=False)
        if not single.empty:
            col = single["Close"]
            closes[sym] = col[sym] if isinstance(col, pd.DataFrame) else col
            print(f"  {sym}: re-downloaded on its own")
    return closes


def fetch_market_caps(symbols: list[str], pause: float = 0.3) -> dict[str, tuple[float | None, str]]:
    out: dict[str, tuple[float | None, str]] = {}
    for i, sym in enumerate(symbols, 1):
        cap, cur = None, ""
        for attempt in range(3):
            try:
                info = yf.Ticker(sym).info or {}
                cap, cur = info.get("marketCap"), info.get("currency", "")
                break
            except Exception as err:
                print(f"  {sym}: {type(err).__name__} (retry)")
                time.sleep(5 * (attempt + 1))
        out[sym] = (cap, cur)
        if i % 50 == 0:
            print(f"  market cap {i}/{len(symbols)}")
        time.sleep(pause)
    return out


def main() -> None:
    args = date_arg(__doc__).parse_args()
    if args.date != today():
        raise SystemExit("Market cap from yfinance is a current value; run this on the scan date.")
    out = DATA / "market" / f"{args.date}.csv"
    if out.exists():
        write_csv_once(pd.DataFrame(), out)
        return
    as_of = dt.date.fromisoformat(args.date)
    universe = read_csv(DATA / "universe" / f"{args.date}.csv")
    symbols = [yf_symbol(t) for t in universe["ticker"]]
    closes = fetch_prices(symbols, as_of)
    caps = fetch_market_caps(symbols)
    retrieved = now_utc()
    rows = []
    for ticker, sym in zip(universe["ticker"], symbols):
        ret, d0, d1 = one_year_return(closes[sym], as_of) if sym in closes else (None, "", "")
        cap, cur = caps.get(sym, (None, ""))
        rows.append({
            "ticker": ticker, "yf_symbol": sym, "as_of_date": args.date,
            "market_cap": cap, "currency": cur, "market_cap_retrieved_at": retrieved,
            "return_1y": ret, "price_start_date": d0, "price_end_date": d1,
        })
    df = pd.DataFrame(rows)
    write_csv_once(df, out)
    print(f"market cap for {df['market_cap'].notna().sum()}, 1y return for {df['return_1y'].notna().sum()} of {len(df)}")


if __name__ == "__main__":
    main()
