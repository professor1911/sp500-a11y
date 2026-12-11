"""The three report figures. Static PNGs for a markdown report: direct labels carry every
meaning that colour carries, the 'blocked' segments are also hatched, and the palette was
checked with the dataviz validator (CVD and normal-vision separation pass; contrast of
orange and aqua on white is below 3:1, so every segment is labelled and tabled)."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, INK_2, GRID = "#191919", "#666666", "#e5e5e5"
OUTCOME_STYLE = {  # outcome -> (label, colour, hatch)
    "scanned": ("Scanned", BLUE, None),
    "blocked": ("Blocked (403 / 429 / challenge)", ORANGE, "///"),
    "other not measured": ("Other not measured", AQUA, None),
}
EDGES = [0, 1, 2, 4, 8, 16, 32, 64, 128, 256]  # bins double in width: equal steps on a log1p scale

plt.rcParams.update({
    "font.size": 11, "axes.titlesize": 13, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.edgecolor": INK_2, "axes.labelcolor": INK, "xtick.color": INK_2, "ytick.color": INK,
    "axes.spines.top": False, "axes.spines.right": False, "figure.facecolor": "white",
    "savefig.facecolor": "white", "savefig.dpi": 200, "savefig.bbox": "tight",
})


def bin_label(lo: int, hi: int | None) -> str:
    if hi is None:
        return f"{lo}+"
    return str(lo) if hi - lo == 1 else f"{lo}–{hi - 1}"


def binned(issues: pd.Series) -> pd.DataFrame:
    x = issues.dropna().astype(int)
    rows = []
    for i, lo in enumerate(EDGES):
        hi = EDGES[i + 1] if i + 1 < len(EDGES) else None
        n = int(((x >= lo) & (x < hi)).sum()) if hi else int((x >= lo).sum())
        rows.append({"bin": bin_label(lo, hi), "companies": n})
    return pd.DataFrame(rows)


def issues_histogram(issues: pd.Series, summary: dict, path: Path) -> None:
    b = binned(issues)
    fig, ax = plt.subplots(figsize=(10.5, 5))
    pos = np.arange(len(b))
    ax.bar(pos, b["companies"], width=0.92, color=BLUE, edgecolor="white", linewidth=2)
    for p, n in zip(pos, b["companies"]):
        ax.text(p, n + 1.5, str(n), ha="center", va="bottom", fontsize=10, color=INK)
    ax.set_xticks(pos, b["bin"])
    ax.set_xlabel("Detected issues on the home page (bins double in width: log(1 + issues) scale)")
    ax.set_ylabel("Companies")
    ax.yaxis.grid(True, color=GRID)
    ax.set_axisbelow(True)
    ax.set_ylim(0, b["companies"].max() * 1.18)
    ax.set_title(f"Most home pages have a few detected issues; {summary['zero_share']:.0%} have none", pad=26)
    ax.text(0, 1.03, f"{summary['n']} scanned companies · median {summary['median']:g} · "
            f"IQR {summary['q1']:g}–{summary['q3']:g} · automated WCAG A/AA checks (axe-core)",
            transform=ax.transAxes, fontsize=10, color=INK_2, va="bottom")
    fig.savefig(path)
    plt.close(fig)


def sector_medians_chart(sm: pd.DataFrame, overall: float, title: str, path: Path) -> None:
    d = sm.sort_values(["median", "sector"], ascending=[True, False]).reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(9, 5.8))
    y = np.arange(len(d))
    ax.hlines(y, d["ci_low"], d["ci_high"], color=BLUE, linewidth=2, alpha=0.55)
    ax.plot(d["median"], y, "o", color=BLUE, markersize=8, markeredgecolor="white", markeredgewidth=2)
    top = d["ci_high"].max()
    for yi, r in d.iterrows():
        ax.text(top + 0.6, yi, f"{r['median']:g}  [{r['ci_low']:g}–{r['ci_high']:g}]", va="center", fontsize=10, color=INK)
    ax.axvline(overall, color=INK_2, linestyle="--", linewidth=1)
    ax.text(overall, len(d) - 0.4, f" all sectors: {overall:g}", color=INK_2, fontsize=10, va="bottom")
    ax.set_yticks(y, [f"{s} (n={n})" for s, n in zip(d["sector"], d["n"])])
    ax.set_xlim(-0.5, top + 4.5)
    ax.set_ylim(-0.7, len(d) + 0.2)
    ax.set_xlabel("Median detected issues per home page, with 95% bootstrap CI (10,000 resamples)")
    ax.xaxis.grid(True, color=GRID)
    ax.set_axisbelow(True)
    ax.set_title(title)
    fig.savefig(path)
    plt.close(fig)


def coverage_table(df: pd.DataFrame, by: str) -> pd.DataFrame:
    t = pd.crosstab(df[by], df["outcome"], normalize="index").reindex(columns=list(OUTCOME_STYLE), fill_value=0)
    t["companies"] = df.groupby(by).size()
    return t


def coverage_chart(df: pd.DataFrame, path: Path) -> None:
    sec = coverage_table(df, "sector").sort_values("scanned")
    d = df.dropna(subset=["cap_quintile"]).copy()
    rng_bn = d.groupby("cap_quintile")["market_cap"].agg(["min", "max"]).div(1e9)
    size = coverage_table(d, "cap_quintile")
    size.index = [f"Q{q} {'smallest ' if q == 1 else 'largest ' if q == 5 else ''}"
                  f"(${rng_bn.loc[q, 'min']:,.0f}–{rng_bn.loc[q, 'max']:,.0f}bn)" for q in size.index]
    size = size.iloc[::-1]
    fig, axes = plt.subplots(2, 1, figsize=(9.5, 8.6), gridspec_kw={"height_ratios": [11, 5]})
    for ax, t, title in [(axes[0], sec, "By sector"), (axes[1], size, "By market-cap quintile")]:
        y = np.arange(len(t))
        left = np.zeros(len(t))
        for key, (label, colour, hatch) in OUTCOME_STYLE.items():
            v = t[key].to_numpy()
            ax.barh(y, v, left=left, color=colour, hatch=hatch, edgecolor="white", linewidth=2, height=0.8, label=label)
            for yi, (l0, w) in enumerate(zip(left, v)):
                if w >= 0.07:
                    ax.text(l0 + w / 2, yi, f"{w:.0%}", ha="center", va="center", fontsize=9.5, color="white" if key == "scanned" else INK,
                            bbox=None if key == "scanned" else dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.85))
            left += v
        ax.set_yticks(y, [f"{i} (n={n})" for i, n in zip(t.index, t["companies"])])
        ax.set_xlim(0, 1)
        ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
        ax.set_title(title, fontsize=11.5, loc="left")
    axes[1].set_xlabel("Share of companies")
    axes[0].legend(ncols=3, loc="lower left", bbox_to_anchor=(0, 1.06), frameon=False, fontsize=10)
    unmeasured = 1 - df["scanned"].mean()
    fig.suptitle(f"{unmeasured:.0%} of companies could not be measured; coverage is lowest in {sec.index[0]}",
                 x=0.01, ha="left", fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
