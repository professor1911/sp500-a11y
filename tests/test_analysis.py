"""Tests for src/analysis: small synthetic frames, no network, no raw data."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from analysis import data, describe, figures, missing, models, returns


def snapshot_rows() -> pd.DataFrame:
    base = {"company": "x", "gics_sub_industry": "", "blocked_type": "none", "serious_issues": "", "critical_issues": "",
            "total_issues": "", "consent_dialog_present": "", "consent_dialog_covers_viewport": "",
            "probe_element_count": "", "cross_domain_redirect": "False"}
    rows = [
        {"ticker": "AAA", "company_id": "c1", "primary_ticker": "True", "gics_sector": "Energy", "status": "scanned",
         "total_issues": "3", "serious_issues": "1", "critical_issues": "0", "consent_dialog_present": "True",
         "consent_dialog_covers_viewport": "False", "probe_element_count": "512"},
        {"ticker": "AAB", "company_id": "c1", "primary_ticker": "False", "gics_sector": "Energy", "status": "scanned",
         "total_issues": "3", "serious_issues": "1", "critical_issues": "0"},
        {"ticker": "BBB", "company_id": "c2", "primary_ticker": "True", "gics_sector": "Utilities", "status": "failed",
         "blocked_type": "http_403"},
        {"ticker": "CCC", "company_id": "c3", "primary_ticker": "True", "gics_sector": "Utilities", "status": "scanned",
         "total_issues": "0", "serious_issues": "0", "critical_issues": "0"},
    ]
    return pd.DataFrame([base | r for r in rows])


def market_rows() -> pd.DataFrame:
    return pd.DataFrame({"ticker": ["AAA", "AAB", "BBB", "CCC"], "market_cap": [2e9, 2e9, 8e9, 4e9],
                         "return_1y": [0.1, 0.1, -0.2, 0.05]})


def test_company_frame_one_row_per_company_and_blank_counts_stay_missing():
    df = data.company_frame(snapshot_rows(), market_rows()).set_index("ticker")
    assert list(df.index) == ["AAA", "BBB", "CCC"]  # secondary share class dropped
    assert df.loc["AAA", "issues"] == 3 and pd.isna(df.loc["BBB", "issues"])  # failed is missing, not zero
    assert df.loc["BBB", "outcome"] == "blocked" and not df.loc["BBB", "scanned"]
    assert bool(df.loc["AAA", "consent_dialog"]) and pd.isna(df.loc["CCC", "consent_dialog"])
    assert df.loc["AAA", "log2_cap"] == pytest.approx(np.log2(2e9))
    assert df.loc["AAA", "log2_elements"] == 9
    assert bool(df.loc["AAA", "any_serious_critical"]) and not bool(df.loc["CCC", "any_serious_critical"])


def test_company_frame_rejects_two_primary_tickers():
    snap = snapshot_rows()
    snap.loc[snap["ticker"] == "AAB", "primary_ticker"] = "True"
    with pytest.raises(ValueError):
        data.company_frame(snap, market_rows())


def test_issue_summary():
    s = describe.issue_summary(pd.Series([0, 0, 1, 4, 10, np.nan]))
    assert (s["n"], s["median"], s["zero_n"]) == (5, 1.0, 2)
    assert s["zero_share"] == pytest.approx(0.4)


def test_bootstrap_median_ci_is_seeded_and_brackets_the_median():
    x = np.arange(50)
    a = describe.bootstrap_median_ci(x, 2000, np.random.default_rng(1))
    b = describe.bootstrap_median_ci(x, 2000, np.random.default_rng(1))
    assert a == b and a[0] <= np.median(x) <= a[1]
    assert describe.bootstrap_median_ci(np.full(9, 3.0), 100, np.random.default_rng(0)) == (3.0, 3.0)


def test_sector_medians_do_not_depend_on_row_order():
    df = pd.DataFrame({"sector": ["A"] * 20 + ["B"] * 20, "issues": list(range(20)) + list(range(5, 25))})
    a = describe.sector_medians(df, 500, 7)
    b = describe.sector_medians(df.sample(frac=1, random_state=3), 500, 7)
    pd.testing.assert_frame_equal(a, b)


def test_kruskal_effect_sizes():
    out = describe.kruskal_effect([np.arange(10), np.arange(10) + 100])
    assert out["epsilon2"] == pytest.approx(out["H"] / 19)
    assert out["eta2_H"] == pytest.approx((out["H"] - 1) / 18)
    same = describe.kruskal_effect([np.arange(10), np.arange(10)])
    assert same["eta2_H"] < 0.01


def test_top_rules_counts_companies_not_issues():
    rules = pd.DataFrame({"ticker": ["A", "A", "B", "C"], "rule_id": ["x", "y", "y", "y"],
                          "impact": ["serious"] * 4, "wcag": ["1.1.1"] * 4, "issues": [50, 1, 1, 1]})
    top = describe.top_rules(rules, n_companies=4, k=2)
    assert list(top["rule_id"]) == ["y", "x"] and list(top["companies"]) == [3, 1]
    assert top.loc[0, "share"] == pytest.approx(0.75)


def test_weighted_median():
    assert missing.weighted_median(np.array([1, 2, 3, 4]), np.ones(4)) == 2
    assert missing.weighted_median(np.array([1, 2, 3, 4]), np.array([1, 1, 1, 10])) == 4


class FakeModel:
    def __init__(self, p): self.p = p
    def predict(self, df): return pd.Series(self.p, index=df.index)


def test_ipw_weights_are_inverse_scan_probability_and_trimmed():
    df = pd.DataFrame({"scanned": [True] * 99 + [False]})
    p_missing = np.r_[np.linspace(0.0, 0.5, 99), 0.9]
    w = missing.ipw_weights(df, FakeModel(p_missing))
    assert pd.isna(w.iloc[-1])
    raw = 1 / (1 - p_missing[:99])
    assert w.max() == pytest.approx(np.quantile(raw, 0.99)) and w.min() == pytest.approx(np.quantile(raw, 0.01))


def test_bounds_treat_unmeasured_as_all_no_and_all_yes():
    df = pd.DataFrame({"scanned": [True, True, True, False], "any_serious_critical": [True, True, False, np.nan]})
    b = missing.bounds(df)
    assert (b["observed"], b["lower"], b["upper"]) == (pytest.approx(2 / 3), 0.5, 0.75)


def test_survival_needs_same_direction_and_ci_excluding_one_everywhere():
    t = pd.DataFrame({
        "spec": ["main", "a", "main", "a"], "term": ["x", "x", "y", "y"],
        "irr": [0.5, 0.6, 1.3, 1.2], "ci_low": [0.3, 0.4, 1.1, 0.9], "ci_high": [0.8, 0.9, 1.5, 1.6], "p": [0.01] * 4})
    s = models.survival(t).set_index("term")
    assert s.loc["x", "survives"] and not s.loc["y", "survives"]
    assert s.loc["y", "excludes_1_in"] == "1/2"


def test_spearman_ci_contains_rho():
    rng = np.random.default_rng(0)
    x = rng.normal(size=200)
    out = returns.spearman_ci(x, x + rng.normal(size=200))
    assert out["ci_low"] < out["rho"] < out["ci_high"] and out["rho"] > 0.5


def test_histogram_bins_cover_every_company():
    s = pd.Series([0, 1, 2, 3, 4, 300, np.nan])
    b = figures.binned(s)
    assert b["companies"].sum() == 6
    assert b.set_index("bin").loc["2–3", "companies"] == 2 and b.iloc[-1]["bin"] == "256+"


def test_min_detectable_rho():
    # Pearson/Fisher approximation: tanh((1.96 + 0.84) / sqrt(n - 3)); Spearman SE adds a little
    assert returns.min_detectable_rho(357) == pytest.approx(0.149, abs=0.002)
    assert returns.min_detectable_rho(54) > returns.min_detectable_rho(357)


def test_exclude_rule_subtracts_counts_and_serious_share():
    from analysis import sensitivity
    df = pd.DataFrame({"ticker": ["A", "B", "C"], "scanned": [True, True, False],
                       "issues": [5.0, 2.0, np.nan], "serious_critical": [2.0, 1.0, np.nan]})
    rules = pd.DataFrame({"ticker": ["A", "A", "B"], "rule_id": ["x", "y", "y"],
                          "impact": ["serious", "minor", "minor"], "issues": [2, 3, 2]})
    out = sensitivity.exclude_rule(df, rules, "x").set_index("ticker")
    assert (out.loc["A", "issues"], out.loc["A", "serious_critical"]) == (3, 0)
    assert not bool(out.loc["A", "any_serious_critical"]) and bool(out.loc["B", "any_serious_critical"])
    assert pd.isna(out.loc["C", "issues"])
    with pytest.raises(ValueError):
        sensitivity.exclude_rule(df.assign(issues=[1.0, 2.0, np.nan]), rules, "x")
