"""Section 4: issues vs 1-year return, descriptive only.

Not a backtest. Issues were measured after the returns (look-ahead bias). This snapshot is the
baseline for forward tests.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.stats.multitest import multipletests

CAVEAT = ("Not a backtest. Issues were measured after the returns (look-ahead bias). "
          "This snapshot is the baseline for forward tests.")


def spearman_ci(x: np.ndarray, y: np.ndarray, level: float = 0.95) -> dict:
    """Spearman rho with a Fisher-z CI using the Bonett-Wright SE sqrt((1 + rho^2/2) / (n - 3))."""
    rho, p = stats.spearmanr(x, y)
    n = len(x)
    z, se = np.arctanh(rho), np.sqrt((1 + rho**2 / 2) / (n - 3))
    q = stats.norm.ppf(0.5 + level / 2)
    return {"n": n, "rho": float(rho), "ci_low": float(np.tanh(z - q * se)), "ci_high": float(np.tanh(z + q * se)), "p": float(p)}


def returns_table(df: pd.DataFrame) -> pd.DataFrame:
    """Overall and within-sector Spearman correlations (Holm across sectors)."""
    d = df[df["scanned"]].dropna(subset=["issues", "return_1y"])
    rows = [{"group": "All sectors", **spearman_ci(d["issues"], d["return_1y"])}]
    for sector, g in sorted(d.groupby("sector")):
        rows.append({"group": sector, **spearman_ci(g["issues"], g["return_1y"])})
    out = pd.DataFrame(rows)
    m = out["group"] != "All sectors"
    out.loc[m, "p_holm"] = multipletests(out.loc[m, "p"], method="holm")[1]
    out["min_detectable_rho"] = out["n"].map(min_detectable_rho)  # 80% power, two-sided 0.05, unadjusted
    return out


def min_detectable_rho(n: int, alpha: float = 0.05, power: float = 0.80) -> float:
    """Smallest |rho| a two-sided test at `alpha` detects with probability `power` (Fisher z,
    Bonett-Wright SE for Spearman, solved by fixed-point iteration)."""
    q = stats.norm.ppf(1 - alpha / 2) + stats.norm.ppf(power)
    rho = np.tanh(q / np.sqrt(n - 3))
    for _ in range(20):
        rho = np.tanh(q * np.sqrt((1 + rho**2 / 2) / (n - 3)))
    return float(rho)
