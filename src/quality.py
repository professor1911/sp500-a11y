"""Step 7: data quality report for a snapshot (printed and saved as markdown).

Output: reports/quality-<label>.md (aggregates only; individual tickers are
named only where a data-handling decision depends on it: duplicates and
share classes). A per-ticker QA list goes to data/qa/<label>.csv, which is
kept out of git.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from common import DATA, REPORTS, date_arg, month_of, write_csv_once, write_text_once


def raw_size_mb(label: str) -> float:
    raw = DATA / "raw" / label
    return sum(p.stat().st_size for p in raw.glob("*.gz")) / 1e6 if raw.exists() else 0.0


def outlier_cutoff(values: pd.Series) -> float:
    """Upper fence: Q3 + 3 x IQR."""
    q1, q3 = values.quantile([0.25, 0.75])
    return float(q3 + 3 * (q3 - q1))


def table(s: pd.Series | pd.DataFrame) -> str:
    return (s.to_frame() if isinstance(s, pd.Series) else s).to_markdown()


def build_report(df: pd.DataFrame, label: str) -> tuple[str, pd.DataFrame]:
    scanned = df[df["status"] == "scanned"]
    with_url = df[df["url"] != ""]
    totals = pd.to_numeric(scanned["total_issues"])
    cutoff = outlier_cutoff(totals) if len(totals) else float("nan")

    qa = df.assign(
        qa_zero_issues=(df["status"] == "scanned") & (pd.to_numeric(df["total_issues"]) == 0),
        qa_outlier=(df["status"] == "scanned") & (pd.to_numeric(df["total_issues"]) > cutoff),
        qa_low_elements=pd.to_numeric(df["probe_element_count"], errors="coerce") < 100,
    )
    flagged = qa[
        qa[["qa_zero_issues", "qa_outlier", "qa_low_elements", "cross_domain_redirect"]].any(axis=1)
        | qa["status"].isin(["failed", "skipped", "suspect_blocked"])
    ]

    zeros = qa[qa["qa_zero_issues"]]
    dup = df[df["duplicate_url"]].sort_values(["url", "ticker"])
    lines = [
        f"# Data quality: snapshot {label}",
        "",
        f"Scan date {df['scan_date'].iloc[0]}; a11ymend {df['a11ymend_version'].iloc[0]}, "
        f"axe-core {df['axe_version'].dropna().iloc[0] if df['axe_version'].notna().any() else '?'}, "
        f"Chromium {df['chromium_version'].dropna().iloc[0] if df['chromium_version'].notna().any() else '?'}.",
        "",
        "## Coverage",
        "",
        f"- Rows (tickers): **{len(df)}**; companies: **{df['company_id'].nunique()}**",
        f"- Tickers with a home page: {len(with_url)} ({len(with_url) / len(df):.1%})",
        f"- Scanned cleanly: **{len(scanned)}** ({len(scanned) / len(df):.1%} of all tickers, "
        f"{len(scanned) / max(len(with_url), 1):.1%} of those with a home page)",
        f"- Companies with at least one scanned ticker: "
        f"{df.loc[df['status'] == 'scanned', 'company_id'].nunique()} of {df['company_id'].nunique()}",
        "",
        "### Status",
        "",
        table(df["status"].value_counts().rename("tickers")),
        "",
        "### Failures and skips by code",
        "",
        table(
            df[df["status"].isin(["failed", "skipped"])].fillna({"error_detail": ""})
            .groupby(["status", "status_code", "error_detail"], dropna=False).size().rename("tickers")
        ) if df["status"].isin(["failed", "skipped"]).any() else "None.",
        "",
        f"Pages retried: {(pd.to_numeric(df['attempts'], errors='coerce') > 1).sum()}; "
        f"recovered on retry: {((pd.to_numeric(df['attempts'], errors='coerce') > 1) & (df['status'] == 'scanned')).sum()}.",
        "",
        "### Coverage by sector",
        "",
        table(
            df.groupby("gics_sector")
            .agg(tickers=("ticker", "size"), scanned=("status", lambda s: (s == "scanned").sum()))
            .assign(coverage=lambda t: (t["scanned"] / t["tickers"]).map("{:.0%}".format))
        ),
        "",
        "## Duplicates",
        "",
        "Share classes of one company share a `company_id` (SEC CIK) and a home page. Both tickers stay in "
        "the CSV; the company-level analysis keeps the row with `primary_ticker` = True.",
        "",
        table(dup[["ticker", "company_id", "url", "primary_ticker"]].set_index("ticker")) if len(dup) else "None.",
        "",
        f"Tickers sharing a URL but not a company_id: "
        f"{(dup.groupby('url')['company_id'].nunique() > 1).sum() if len(dup) else 0}.",
        "",
        "## Possibly distorted pages",
        "",
        f"- Marked `suspect_blocked` (challenge text or under 30 elements): "
        f"**{(df['status'] == 'suspect_blocked').sum()}**",
        "",
        table(df.loc[df["status"] == "suspect_blocked", "suspect_reason"].str.split(":").str[0]
              .value_counts().rename("pages")) if (df["status"] == "suspect_blocked").any() else "",
        "",
        f"- Cross-domain redirects (kept, flagged): {int(df['cross_domain_redirect'].fillna(False).astype(bool).sum())}",
        f"- Scanned with a visible consent banner: {int(scanned['consent_banner_visible'].astype(str).eq('True').sum())} "
        f"of {len(scanned)}",
        f"- Scanned with fewer than 100 elements: {int(qa.loc[qa['status'] == 'scanned', 'qa_low_elements'].sum())}",
        "",
        "## Suspicious zeros",
        "",
        f"Scanned pages with zero detected issues: **{len(zeros)}**. "
        f"Of these, {int(zeros['consent_banner_visible'].astype(str).eq('True').sum())} showed a consent banner and "
        f"{int(zeros['qa_low_elements'].sum())} had fewer than 100 elements. Zero means no issue was *detected* by "
        "the automated rules, not that the page is accessible.",
        "",
        "## Distribution and outliers",
        "",
        table(totals.describe().rename("total_issues").round(1)) if len(totals) else "No scanned pages.",
        "",
        f"Upper fence (Q3 + 3 x IQR): {cutoff:.0f} issues; pages above it: {int(qa['qa_outlier'].sum())}. "
        "Outliers are kept; they are listed per ticker only in the local QA file.",
        "",
        "## Raw data",
        "",
        f"Gzipped raw reports and probes: {raw_size_mb(label):.1f} MB in `data/raw/{label}/` "
        "(kept out of git because they contain HTML snippets; available on request).",
        "",
    ]
    return "\n".join(lines), flagged


def main() -> None:
    p = date_arg(__doc__)
    p.add_argument("--label", help="snapshot label (default: month of --date)")
    args = p.parse_args()
    label = args.label or month_of(args.date)
    df = pd.read_csv(DATA / "processed" / f"snapshot-{label}.csv", dtype={"ticker": str}, keep_default_na=False,
                     na_values=[""])
    df["url"] = df["url"].fillna("")
    text, flagged = build_report(df, label)
    print(text)
    write_text_once(text, REPORTS / f"quality-{label}.md")
    write_csv_once(flagged, DATA / "qa" / f"{label}.csv")


if __name__ == "__main__":
    main()
