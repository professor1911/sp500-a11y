"""Section 1: distribution of issues, top rules, sector medians, Kruskal-Wallis."""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.multitest import multipletests


def issue_summary(issues: pd.Series) -> dict:
    x = issues.dropna().to_numpy(dtype=float)
    q1, med, q3 = np.percentile(x, [25, 50, 75])
    return {"n": int(len(x)), "median": float(med), "q1": float(q1), "q3": float(q3),
            "iqr": float(q3 - q1), "mean": float(x.mean()), "max": float(x.max()),
            "zero_share": float((x == 0).mean()), "zero_n": int((x == 0).sum())}


def bootstrap_median_ci(values: np.ndarray, n_boot: int, rng: np.random.Generator,
                        level: float = 0.95) -> tuple[float, float]:
    """Percentile bootstrap CI for the median."""
    values = np.asarray(values, dtype=float)
    meds = np.median(rng.choice(values, size=(n_boot, len(values)), replace=True), axis=1)
    a = (1 - level) / 2
    lo, hi = np.quantile(meds, [a, 1 - a])
    return float(lo), float(hi)


def sector_medians(df: pd.DataFrame, n_boot: int, seed: int) -> pd.DataFrame:
    """Median issues per sector with 95% bootstrap CIs; sectors in alphabetical order, each
    with its own generator derived from the seed so results do not depend on order."""
    rows = []
    for i, (sector, g) in enumerate(sorted(df.dropna(subset=["issues"]).groupby("sector"))):
        rng = np.random.default_rng([seed, i])
        lo, hi = bootstrap_median_ci(np.sort(g["issues"].to_numpy()), n_boot, rng)  # sorted: row order cannot matter
        rows.append({"sector": sector, "n": len(g), "median": float(g["issues"].median()), "ci_low": lo, "ci_high": hi})
    return pd.DataFrame(rows)


def kruskal_effect(groups: list[np.ndarray]) -> dict:
    """Kruskal-Wallis H with two effect sizes: epsilon^2 = H / (n - 1) and
    eta^2_H = (H - k + 1) / (n - k) (share of rank variance explained by group)."""
    h, p = stats.kruskal(*groups)
    n, k = sum(len(g) for g in groups), len(groups)
    return {"H": float(h), "df": k - 1, "p": float(p), "n": n,
            "epsilon2": float(h / (n - 1)), "eta2_H": float((h - k + 1) / (n - k))}


def kruskal_by_sector(df: pd.DataFrame) -> dict:
    """Kruskal-Wallis across sectors. eta^2_H corrects for chance (about 0 when sectors do not
    differ); epsilon^2 does not (its expected value under no difference is about (k-1)/(n-1)).
    No bootstrap CI: resampling inflates H, so a percentile CI for either would be biased upward."""
    d = df.dropna(subset=["issues"])
    out = kruskal_effect([g["issues"].to_numpy() for _, g in sorted(d.groupby("sector"))])
    out["epsilon2_null"] = out["df"] / (out["n"] - 1)
    return out


def sector_vs_rest(df: pd.DataFrame) -> pd.DataFrame:
    """Each sector against all other scanned companies: Mann-Whitney U, rank-biserial r
    (positive = more issues in the sector), Holm-adjusted p across sectors."""
    d = df.dropna(subset=["issues"])
    rows = []
    for sector, g in sorted(d.groupby("sector")):
        a, b = g["issues"].to_numpy(), d.loc[d["sector"] != sector, "issues"].to_numpy()
        u, p = stats.mannwhitneyu(a, b, alternative="two-sided")
        rows.append({"sector": sector, "n": len(a), "rank_biserial": float(2 * u / (len(a) * len(b)) - 1), "p": float(p)})
    out = pd.DataFrame(rows)
    out["p_holm"] = multipletests(out["p"], method="holm")[1]
    return out


def top_rules(rules: pd.DataFrame, n_companies: int, k: int = 10) -> pd.DataFrame:
    """Rules ranked by how many companies have at least one issue of that rule."""
    g = rules[rules["issues"] > 0].groupby("rule_id")
    out = pd.DataFrame({
        "companies": g["ticker"].nunique(),
        "impact": g["impact"].agg(lambda s: s.mode().iloc[0]),
        "wcag": g["wcag"].agg(lambda s: s.dropna().mode().iloc[0] if s.notna().any() else ""),
        "issues": g["issues"].sum(),
    })
    out["share"] = out["companies"] / n_companies
    return out.sort_values(["companies", "issues"], ascending=False).head(k).reset_index()
