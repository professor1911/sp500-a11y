"""Load one snapshot as one row per company, joined to market data."""

from __future__ import annotations

import numpy as np
import pandas as pd

from common import DATA, read_csv
from quality import add_market, outcome

REFERENCE_SECTOR = "Industrials"  # largest sector; reference level in every model


def to_bool(s: pd.Series) -> pd.Series:
    """'True'/'False'/'' -> True/False/NA (nullable boolean)."""
    return s.map({"True": True, "False": False}).astype("boolean")


def company_frame(snapshot: pd.DataFrame, market: pd.DataFrame) -> pd.DataFrame:
    """One row per company (primary ticker; secondary share classes dropped).

    Columns added: outcome (scanned / blocked / other not measured), scanned (bool),
    issues and serious_critical (scanned rows only), consent_dialog / covers (nullable bool),
    log2_cap, return_1y, cap_quintile, log2_elements, cross_domain.
    """
    df = snapshot[snapshot["primary_ticker"] == "True"].copy()
    if df["company_id"].duplicated().any():
        raise ValueError("more than one primary ticker per company")
    df = add_market(df, market)
    df["outcome"] = [outcome(s, b) for s, b in zip(df["status"], df["blocked_type"])]
    df["scanned"] = df["status"] == "scanned"
    num = lambda c: pd.to_numeric(df[c], errors="coerce")  # noqa: E731
    df["issues"] = num("total_issues").where(df["scanned"])
    df["serious_critical"] = (num("serious_issues") + num("critical_issues")).where(df["scanned"])
    df["any_serious_critical"] = (df["serious_critical"] > 0).where(df["scanned"])
    df["consent_dialog"] = to_bool(df["consent_dialog_present"])
    df["covers"] = to_bool(df["consent_dialog_covers_viewport"])
    df["log2_cap"] = np.log2(df["market_cap"])
    df["log2_elements"] = np.log2(num("probe_element_count"))
    df["cross_domain"] = df["cross_domain_redirect"] == "True"
    df["sector"] = df["gics_sector"]
    return df.reset_index(drop=True)


def load(label: str, date: str) -> pd.DataFrame:
    snapshot = read_csv(DATA / "processed" / f"snapshot-{label}.csv")
    market = pd.read_csv(DATA / "market" / f"{date}.csv", dtype={"ticker": str})
    return company_frame(snapshot, market)


def load_rules(label: str, companies: pd.DataFrame) -> pd.DataFrame:
    """Per-rule counts (data/processed/rules-<label>.csv) for the companies' primary tickers."""
    rules = pd.read_csv(DATA / "processed" / f"rules-{label}.csv", dtype={"ticker": str, "wcag": str})
    keep = set(companies.loc[companies["scanned"], "ticker"])
    return rules[rules["ticker"].isin(keep)].reset_index(drop=True)
