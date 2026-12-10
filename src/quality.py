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
    return sum(p.stat().st_size for p in raw.rglob("*.gz")) / 1e6 if raw.exists() else 0.0


def outlier_cutoff(values: pd.Series) -> float:
    """Upper fence: Q3 + 3 x IQR."""
    q1, q3 = values.quantile([0.25, 0.75])
    return float(q3 + 3 * (q3 - q1))


def table(s: pd.Series | pd.DataFrame) -> str:
    return (s.to_frame() if isinstance(s, pd.Series) else s).to_markdown()


def outcome(status: str, blocked: str) -> str:
    """Company outcome for the missingness comparison."""
    if status == "scanned":
        return "scanned"
    if blocked in ("http_403", "http_429", "challenge_page"):
        return "blocked"
    return "other not measured"


def add_market(df: pd.DataFrame, market: pd.DataFrame | None) -> pd.DataFrame:
    """Attach market cap, 1y return and market-cap quintile (1 = smallest), computed over companies
    (primary tickers), and shared with the company's other share-class ticker."""
    if market is None:
        return df.assign(market_cap=float("nan"), return_1y=float("nan"), cap_quintile=pd.NA)
    m = market[["ticker", "market_cap", "return_1y"]].copy()
    m["market_cap"] = pd.to_numeric(m["market_cap"], errors="coerce")
    m["return_1y"] = pd.to_numeric(m["return_1y"], errors="coerce")
    out = df.merge(m, on="ticker", how="left")
    prim = out[out["primary_ticker"].astype(str) == "True"].dropna(subset=["market_cap"])
    q = pd.qcut(prim["market_cap"], 5, labels=[1, 2, 3, 4, 5])
    by_company = dict(zip(prim["company_id"], q.astype(int)))
    out["cap_quintile"] = out["company_id"].map(by_company).astype("Int64")
    return out


def coverage_by(df: pd.DataFrame, col: str) -> pd.DataFrame:
    return (
        df.groupby(col, dropna=False)
        .agg(companies=("company_id", "size"), scanned=("status", lambda s: (s == "scanned").sum()),
             blocked=("outcome", lambda s: (s == "blocked").sum()))
        .assign(coverage=lambda t: (t["scanned"] / t["companies"]).map("{:.0%}".format))
    )


def missingness(companies: pd.DataFrame) -> pd.DataFrame:
    """Compare scanned, blocked and otherwise-missing companies on size, return and sector mix."""
    g = companies.groupby("outcome")
    out = pd.DataFrame({
        "companies": g.size(),
        "median market cap ($bn)": g["market_cap"].median().div(1e9).round(1),
        "share in top cap quintile": g["cap_quintile"].apply(lambda s: (s == 5).mean()).map("{:.0%}".format),
        "share in bottom cap quintile": g["cap_quintile"].apply(lambda s: (s == 1).mean()).map("{:.0%}".format),
        "median 1y return": g["return_1y"].median().map(lambda v: "" if pd.isna(v) else f"{v:+.1%}"),
        "largest sector": g["gics_sector"].agg(lambda s: f"{s.mode().iloc[0]} ({(s == s.mode().iloc[0]).mean():.0%})"),
    })
    order = [o for o in ["scanned", "blocked", "other not measured"] if o in out.index]
    return out.loc[order]


def first_value(col: pd.Series) -> str:
    vals = [v for v in col.dropna().astype(str) if v]
    return vals[0] if vals else "?"


def build_report(df: pd.DataFrame, label: str, market: pd.DataFrame | None = None) -> tuple[str, pd.DataFrame]:
    df = add_market(df, market)
    df["outcome"] = [outcome(s, b) for s, b in zip(df["status"], df["blocked_type"].fillna("none"))]
    companies = df[df["primary_ticker"].astype(str) == "True"]
    scanned = df[df["status"] == "scanned"]
    with_url = df[df["url"] != ""]
    totals = pd.to_numeric(scanned["total_issues"], errors="coerce").dropna()
    cutoff = outlier_cutoff(totals) if len(totals) else float("nan")

    qa = df.assign(
        qa_zero_issues=(df["status"] == "scanned") & (pd.to_numeric(df["total_issues"], errors="coerce") == 0),
        qa_outlier=(df["status"] == "scanned") & (pd.to_numeric(df["total_issues"], errors="coerce") > cutoff),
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
        f"Scan date {df['scan_date'].iloc[0]}; a11ymend {first_value(df['a11ymend_version'])}, "
        f"axe-core {first_value(df['axe_version'])}, Chromium {first_value(df['chromium_version'])}.",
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
        "### Blocking",
        "",
        "`blocked_type` on the last attempt (tickers). `http_403`/`http_429`: the site refused the page; "
        "`challenge_page`: a bot challenge was loaded instead of the home page.",
        "",
        table(pd.crosstab(df["attempt1_blocked_type"].replace("", "not attempted"),
                          df["blocked_type"].fillna("none"), margins=True, margins_name="total")
              .rename_axis(index="attempt 1", columns="last attempt")),
        "",
        f"Pages retried (at least 2 hours after the first attempt; median gap "
        f"{pd.to_numeric(df['retry_gap_minutes'], errors='coerce').median():.0f} min): "
        f"{(pd.to_numeric(df['attempt_count']) > 1).sum()}; "
        f"scanned on the retry: {((pd.to_numeric(df['attempt_count']) > 1) & (df['status'] == 'scanned')).sum()}.",
        "",
        "### Coverage by sector (companies)",
        "",
        table(coverage_by(companies, "gics_sector")),
        "",
        "### Coverage by market-cap quintile (companies; 1 = smallest)",
        "",
        table(coverage_by(companies, "cap_quintile")) if companies["cap_quintile"].notna().any()
        else "No market data for this snapshot.",
        "",
        "### Missingness: blocked vs scanned companies",
        "",
        "If blocked companies differ from scanned ones in size, return or sector, analyses of the scanned "
        "set are not representative of the index and need weighting or bounds.",
        "",
        table(missingness(companies)) if companies["market_cap"].notna().any() else "No market data.",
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
        f"- Marked `suspect_blocked` (challenge text, under 30 elements, or under 100 characters of "
        f"visible text at load = `empty_render`): "
        f"**{(df['status'] == 'suspect_blocked').sum()}**",
        "",
        table(df.loc[df["status"] == "suspect_blocked", "suspect_reason"].str.split(":").str[0]
              .value_counts().rename("pages")) if (df["status"] == "suspect_blocked").any() else "",
        "",
        f"- Cross-domain redirects (kept, flagged): {int(df['cross_domain_redirect'].fillna(False).astype(bool).sum())}",
        f"- Scanned with a visible consent banner (known selectors): "
        f"{int(scanned['consent_banner_visible'].astype(str).eq('True').sum())} of {len(scanned)}",
        f"- Scanned with a consent dialog (structure + text): "
        f"{int(scanned['consent_dialog_present'].astype(str).eq('True').sum())} of {len(scanned)}; "
        f"covering at least half of the first screen (`consent_dialog_covers_viewport`): "
        f"**{int(scanned['consent_dialog_covers_viewport'].astype(str).eq('True').sum())}**; "
        f"not measured by the re-probe: {int(scanned['consent_dialog_present'].astype(str).isin(['', 'nan', 'None']).sum())}",
        f"- Scanned with fewer than 100 elements: {int(qa.loc[qa['status'] == 'scanned', 'qa_low_elements'].sum())}",
        "",
        "## Suspicious zeros",
        "",
        f"Scanned pages with zero detected issues: **{len(zeros)}**. "
        f"Of these, {int(zeros['consent_dialog_present'].astype(str).eq('True').sum())} had a consent dialog "
        f"({int(zeros['consent_dialog_covers_viewport'].astype(str).eq('True').sum())} covering at least half of the "
        f"first screen) and "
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
    df = pd.read_csv(DATA / "processed" / f"snapshot-{label}.csv", dtype=str, keep_default_na=False)
    for c in ["primary_ticker", "cross_domain_redirect", "duplicate_url", "share_class_duplicate"]:
        df[c] = df[c] == "True"
    market_path = DATA / "market" / f"{df['scan_date'].iloc[0]}.csv"
    market = pd.read_csv(market_path, dtype={"ticker": str}) if market_path.exists() else None
    text, flagged = build_report(df, label, market)
    print(text)
    write_text_once(text, REPORTS / f"quality-{label}.md")
    write_csv_once(flagged, DATA / "qa" / f"{label}.csv")


if __name__ == "__main__":
    main()
