"""Findings 2-4 with one rule's issues removed (robustness to a single rule)."""

from __future__ import annotations

import pandas as pd

from analysis import describe, missing

SERIOUS = ("serious", "critical")


def exclude_rule(df: pd.DataFrame, rules: pd.DataFrame, rule_id: str) -> pd.DataFrame:
    """Company frame with `rule_id`'s issues subtracted from issues and serious_critical
    (scanned companies only; per-ticker counts from the per-rule file)."""
    r = rules[rules["rule_id"] == rule_id]
    total = r.groupby("ticker")["issues"].sum()
    severe = r[r["impact"].isin(SERIOUS)].groupby("ticker")["issues"].sum()
    out = df.copy()
    out["issues"] = out["issues"] - out["ticker"].map(total).fillna(0).where(out["scanned"])
    out["serious_critical"] = out["serious_critical"] - out["ticker"].map(severe).fillna(0).where(out["scanned"])
    out["any_serious_critical"] = (out["serious_critical"] > 0).where(out["scanned"])
    if (out["issues"] < 0).any() or (out["serious_critical"] < 0).any():
        raise ValueError("rule counts exceed company totals")
    return out


def compare(df: pd.DataFrame, rules: pd.DataFrame, rule_id: str) -> dict:
    """Findings 2-4 with all rules and without `rule_id`."""
    alt = exclude_rule(df, rules, rule_id)
    n = int(df["scanned"].sum())
    side = {}
    for name, d, rl in [("all rules", df, rules), (f"without {rule_id}", alt, rules[rules["rule_id"] != rule_id])]:
        s, b = describe.issue_summary(d["issues"]), missing.bounds(d)
        side[name] = {"median": s["median"], "q1": s["q1"], "q3": s["q3"], "zero_n": s["zero_n"],
                      "zero_share": s["zero_share"], "serious_critical": b["observed"],
                      "serious_critical_ci": b["observed_ci"], "lower": b["lower"], "upper": b["upper"],
                      "top_rules": describe.top_rules(rl, n)}
    return {"rule": rule_id, "versions": side}


def compare_table(c: dict) -> pd.DataFrame:
    rows = {}
    for name, v in c["versions"].items():
        lo, hi = v["serious_critical_ci"]
        rows[name] = {
            "median issues (IQR)": f"{v['median']:g} ({v['q1']:g}–{v['q3']:g})",
            "zero detected issues": f"{v['zero_n']} ({v['zero_share']:.1%})",
            "≥1 serious/critical, scanned (95% CI)": f"{v['serious_critical']:.1%} ({lo:.1%}–{hi:.1%})",
            "≥1 serious/critical, all 500: bounds": f"{v['lower']:.1%} – {v['upper']:.1%}",
        }
    return pd.DataFrame(rows)


def top_rules_side_by_side(c: dict) -> pd.DataFrame:
    cols = {}
    for name, v in c["versions"].items():
        t = v["top_rules"]
        cols[name] = [f"{r} ({s:.0%})" for r, s in zip(t["rule_id"], t["share"])]
    return pd.DataFrame(cols, index=range(1, 11))
