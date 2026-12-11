"""Section 3: negative binomial models of issues per home page, with robustness checks."""

from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm
import statsmodels.formula.api as smf

from analysis.missing import SECTOR, ratio_table
from quality import outlier_cutoff

MAIN = f"issues ~ log2_cap + {SECTOR} + dialog + covers_screen"
KEY_TERMS = ["market cap (per doubling)", "consent dialog present", "dialog covers first screen"]
TERM_NAMES = {"dialog": "consent dialog present", "covers_screen": "dialog covers first screen",
              "cross": "cross-domain redirect", "log2_elements": "page elements (per doubling)"}


def model_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Scanned companies with a measured consent dialog and a market cap (complete cases)."""
    d = df[df["scanned"]].dropna(subset=["issues", "log2_cap", "consent_dialog", "covers"]).copy()
    d["dialog"] = d["consent_dialog"].astype(int)
    d["covers_screen"] = d["covers"].astype(int)
    d["cross"] = d["cross_domain"].astype(int)
    return d


def fit_nb(d: pd.DataFrame, formula: str = MAIN):
    """NB2 by maximum likelihood (dispersion estimated), heteroskedasticity-robust (HC1) SEs."""
    return smf.negativebinomial(formula, data=d).fit(disp=False, maxiter=500, cov_type="HC1")


def fit_nb_weighted(d: pd.DataFrame, weights: pd.Series, alpha: float, formula: str = MAIN):
    """IPW version: GLM NB2 with the dispersion fixed at the unweighted estimate, the weights as
    variance weights, HC1 SEs."""
    fam = sm.families.NegativeBinomial(alpha=alpha)
    return smf.glm(formula, data=d, family=fam, var_weights=weights.loc[d.index]).fit(cov_type="HC1")


def irr_table(res) -> pd.DataFrame:
    """Incidence rate ratios with 95% CIs; Holm over the sector terms."""
    out = ratio_table(res, holm_prefix="sector: ").drop(index="alpha", errors="ignore")
    out.index = [TERM_NAMES.get(t, t) for t in out.index]
    return out.rename(columns={"ratio": "irr"})


def robustness(df: pd.DataFrame, weights: pd.Series) -> tuple[dict, pd.DataFrame]:
    """Main model and four checks. Returns (fits by name, long table of key-term IRRs)."""
    d = model_frame(df)
    fence = outlier_cutoff(df.loc[df["scanned"], "issues"])
    main = fit_nb(d)
    alpha = float(main.params["alpha"])
    fits = {
        "main": (main, len(d)),
        "(a) no dialog covering first screen": (fit_nb(d[d["covers_screen"] == 0], MAIN.replace(" + covers_screen", "")),
                                                int((d["covers_screen"] == 0).sum())),
        f"(b) no outliers (> {fence:g} issues)": (fit_nb(d[d["issues"] <= fence]), int((d["issues"] <= fence).sum())),
        "(c) IPW-weighted": (fit_nb_weighted(d, weights, alpha), len(d)),
        "(d) + page elements, cross-domain redirect": (fit_nb(d, MAIN + " + log2_elements + cross"), len(d)),
    }
    main_t = irr_table(main)
    # also track any sector term that is significant after Holm in the main model
    tracked = KEY_TERMS + [t for t in main_t.index if t.startswith("sector: ") and main_t.loc[t, "p_holm"] < 0.05]
    rows = []
    for name, (res, n) in fits.items():
        t = irr_table(res)
        for term in tracked:
            if term in t.index:
                r = t.loc[term]
                rows.append({"spec": name, "n": n, "term": term, "irr": r["irr"], "ci_low": r["ci_low"],
                             "ci_high": r["ci_high"], "p": r["p"]})
    return {k: v[0] for k, v in fits.items()}, pd.DataFrame(rows)


def survival(table: pd.DataFrame) -> pd.DataFrame:
    """Per key term: does every specification agree with the main model in direction, and does
    its 95% CI exclude 1?"""
    out = []
    for term, g in table.groupby("term", sort=False):
        main = g[g["spec"] == "main"].iloc[0]
        direction = np.sign(np.log(main["irr"]))
        same = (np.sign(np.log(g["irr"])) == direction).all()
        excl = ((g["ci_low"] > 1) | (g["ci_high"] < 1))
        out.append({"term": term, "main_irr": main["irr"], "main_excludes_1": bool(excl[g["spec"] == "main"].iloc[0]),
                    "same_direction_all": bool(same), "excludes_1_in": f"{int(excl.sum())}/{len(g)}",
                    "survives": bool(same and excl.all())})
    return pd.DataFrame(out)
