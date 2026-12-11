"""Section 2: who is missing, inverse-probability weights, bounds."""

from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from statsmodels.stats.proportion import proportion_confint

from analysis.data import REFERENCE_SECTOR

SECTOR = f"C(sector, Treatment('{REFERENCE_SECTOR}'))"


def missing_model(df: pd.DataFrame):
    """Logit: not measured (1) vs scanned (0) on log2(market cap) + sector, all companies."""
    d = df.dropna(subset=["log2_cap"]).assign(missing=lambda t: (~t["scanned"]).astype(int))
    return smf.logit(f"missing ~ log2_cap + {SECTOR}", data=d).fit(disp=False)


def ratio_table(res, holm_prefix: str | None = None) -> pd.DataFrame:
    """exp(coefficients) with 95% CIs; Holm-adjusted p over terms starting with holm_prefix."""
    from statsmodels.stats.multitest import multipletests
    ci = res.conf_int()
    out = pd.DataFrame({"ratio": np.exp(res.params), "ci_low": np.exp(ci[0]), "ci_high": np.exp(ci[1]), "p": res.pvalues})
    out = out.drop(index="Intercept", errors="ignore")
    out.index = [clean_term(t) for t in out.index]
    if holm_prefix:
        m = out.index.str.startswith(holm_prefix)
        out.loc[m, "p_holm"] = multipletests(out.loc[m, "p"], method="holm")[1]
    return out


def clean_term(term: str) -> str:
    if term.startswith("C(sector"):
        return "sector: " + term.split("[T.")[1].rstrip("]")
    return {"log2_cap": "market cap (per doubling)", "consent_dialog[T.True]": "consent dialog present",
            "covers[T.True]": "dialog covers first screen", "cross_domain[T.True]": "cross-domain redirect",
            "log2_elements": "page elements (per doubling)"}.get(term, term)


def ipw_weights(df: pd.DataFrame, res, trim: tuple[float, float] = (0.01, 0.99)) -> pd.Series:
    """Weights for scanned companies: 1 / P(scanned | size, sector) from the missingness model,
    clipped at the given percentiles of the scanned companies' weights. Others get NaN."""
    p_missing = res.predict(df)
    w = (1 / (1 - p_missing)).where(df["scanned"])
    lo, hi = w.dropna().quantile(list(trim))
    return w.clip(lo, hi)


def weighted_median(values: np.ndarray, weights: np.ndarray) -> float:
    """Smallest value at which the cumulative weight reaches half the total."""
    order = np.argsort(values, kind="stable")
    v, w = np.asarray(values, float)[order], np.asarray(weights, float)[order]
    cum = np.cumsum(w)
    return float(v[np.searchsorted(cum, cum[-1] / 2)])


def weighted_vs_unweighted(df: pd.DataFrame, w: pd.Series) -> pd.DataFrame:
    """Sector and overall median issues, unweighted and IPW-weighted."""
    d = df.assign(w=w).dropna(subset=["issues", "w"])
    rows = [{"sector": s, "n": len(g), "unweighted": float(g["issues"].median()),
             "weighted": weighted_median(g["issues"].to_numpy(), g["w"].to_numpy())}
            for s, g in sorted(d.groupby("sector"))]
    rows.append({"sector": "All sectors", "n": len(d), "unweighted": float(d["issues"].median()),
                 "weighted": weighted_median(d["issues"].to_numpy(), d["w"].to_numpy())})
    return pd.DataFrame(rows)


def balance(df: pd.DataFrame, w: pd.Series) -> pd.DataFrame:
    """Sector shares and median log2 cap: whole index vs scanned (unweighted and weighted)."""
    s = df[df["scanned"]].assign(w=w)
    out = pd.DataFrame({
        "index": df["sector"].value_counts(normalize=True),
        "scanned": s["sector"].value_counts(normalize=True),
        "scanned_weighted": s.groupby("sector")["w"].sum() / s["w"].sum(),
    }).fillna(0.0)
    out.loc["median market cap ($bn)"] = [
        df["market_cap"].median() / 1e9, s["market_cap"].median() / 1e9,
        weighted_median(s["market_cap"].to_numpy(), s["w"].to_numpy()) / 1e9]
    return out


def bounds(df: pd.DataFrame, col: str = "any_serious_critical") -> dict:
    """Share of all companies with the outcome: observed among scanned, and the bounds when
    every unmeasured company is assumed to have it (upper) or not (lower)."""
    yes = int(df.loc[df["scanned"], col].astype(bool).sum())
    n_scanned, n_all = int(df["scanned"].sum()), len(df)
    unmeasured = n_all - n_scanned
    lo, hi = proportion_confint(yes, n_scanned, method="wilson")
    return {"yes": yes, "scanned": n_scanned, "unmeasured": unmeasured, "companies": n_all,
            "observed": yes / n_scanned, "observed_ci": [float(lo), float(hi)], "lower": yes / n_all, "upper": (yes + unmeasured) / n_all}
