"""Step 8: issues per rule, one row per scanned ticker and axe rule (long format).

The snapshot CSV has a column for each of a fixed list of rules and lumps the rest into
`other_rule_issues`; some frequent rules (for example `label-content-name-mismatch`) are in
that remainder. This file keeps every rule, from the same raw reports (the final attempt of
each scanned page), as counts only: no selectors or HTML.

Output: data/processed/rules-<label>.csv
  ticker, company_id, rule_id, impact, wcag, issues
"""

from __future__ import annotations

from collections import Counter

import pandas as pd

from common import DATA, date_arg, month_of, read_csv, write_csv_once
from scan import page_slug, read_report

RULE_COLS = ["ticker", "company_id", "rule_id", "impact", "wcag", "issues"]


def page_rules(page: dict) -> pd.DataFrame:
    """Issue counts by rule for one report page, with the rule's impact and WCAG criteria."""
    counts = Counter(i["ruleId"] for i in page.get("issues", []))
    meta = {i["ruleId"]: (i.get("impact") or "", ";".join(i.get("wcag") or [])) for i in page.get("issues", [])}
    rows = [{"rule_id": r, "impact": meta[r][0], "wcag": meta[r][1], "issues": n} for r, n in sorted(counts.items())]
    by_rule = page.get("summary", {}).get("byRule", {})
    if {r["rule_id"]: r["issues"] for r in rows} != {k: v for k, v in by_rule.items() if v}:
        raise ValueError(f"issue list and summary disagree for {page.get('url')}")
    return pd.DataFrame(rows, columns=["rule_id", "impact", "wcag", "issues"])


def build(label: str) -> pd.DataFrame:
    snap = read_csv(DATA / "processed" / f"snapshot-{label}.csv")
    scanned = snap[snap["status"] == "scanned"]
    parts = []
    for ticker, company_id, url, attempt in scanned[["ticker", "company_id", "url", "attempt_count"]].itertuples(index=False):
        report = read_report(DATA / "raw" / label / f"attempt-{attempt}" / f"{page_slug(url)}.json.gz")
        (page,) = [p for p in report["pages"] if p["url"] == url]
        parts.append(page_rules(page).assign(ticker=ticker, company_id=company_id))
    out = pd.concat(parts, ignore_index=True)[RULE_COLS]
    totals = out.groupby("ticker")["issues"].sum().reindex(scanned["ticker"], fill_value=0)
    expected = pd.to_numeric(scanned.set_index("ticker")["total_issues"])
    if (totals.to_numpy() != expected.loc[totals.index].to_numpy()).any():
        raise ValueError("rule counts do not add up to total_issues")
    return out.sort_values(["ticker", "rule_id"]).reset_index(drop=True)


def main() -> None:
    args = date_arg(__doc__).parse_args()
    label = month_of(args.date)
    out = build(label)
    write_csv_once(out, DATA / "processed" / f"rules-{label}.csv")
    print(f"{out['ticker'].nunique()} tickers, {out['rule_id'].nunique()} rules, {len(out)} rows")


if __name__ == "__main__":
    main()
