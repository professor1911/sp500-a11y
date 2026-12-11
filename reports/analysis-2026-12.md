# Home-page accessibility of S&P 500 companies: snapshot 2026-12

One automated scan of each company's home page on 2026-12-10 (a11ymend 0.2.0, axe-core 4.14.1, WCAG 2.2
A/AA rules), joined to sector, market cap and 1-year return. Unit: the company (500; secondary share
classes dropped). Every number below comes from `src/analysis/run.py`. All tables are in
[analysis-2026-12-tables.md](analysis-2026-12-tables.md) and the code walk-through is in
`notebooks/analysis-2026-12.ipynb`. Results are reported by sector and in aggregate only.

## Key findings

1. **28% of companies could not be measured, and they are not a random subset.** 358 of 500 home pages
   were scanned. 80 blocked the scanner (HTTP 403/429 or a bot challenge) and 62 were not measured for
   other reasons (robots.txt, timeouts, near-empty renders). Coverage ranges from 50% in Consumer
   Discretionary to 82% in Consumer Staples. Consumer Discretionary companies had 2.8 times the odds of not
   being measured compared with Industrials (95% CI 1.3–5.9; Holm-adjusted p = 0.07). Larger companies
   were slightly more often missing: odds ratio 1.11 per doubling of market cap (0.98–1.26).
2. **The typical home page has a handful of detected issues, and one in five has none.** The median is 4
   (IQR 1–11). 72 of 358 scanned companies (20%) had no detected issue. A few pages have very many: 13
   exceed 41 issues and the maximum is 266. In the screenshot checks, some zero-issue pages sat behind a
   cookie dialog, so a zero is an upper bound on "clean". In the latest check of 5 zero-issue pages, 3
   looked like real zeros.
3. **Most measured companies have at least one serious or critical issue: 80% (75–84%).** Across all 500
   companies the share lies between **57%** (if every unmeasured company had none) and **85%** (if every
   one had at least one). The data cannot narrow this further.
4. **A few rules account for most problems.** Ranked by companies affected: the accessible name doesn't
   contain the visible label (`label-content-name-mismatch`, WCAG 2.5.3) on 41% of companies; text colour
   contrast (1.4.3) 30%; links without a name (2.4.4/4.1.2) 23%; images without alt text (1.1.1) 17%;
   touch targets too small (2.5.8) 15%.
5. **Sectors differ little.** Sector medians run from 1 (Energy) to 7 (Materials), but their 95%
   bootstrap CIs overlap widely. A Kruskal–Wallis test across the 11 sectors gives p = 0.11, and sector
   explains about 2% of the rank variation (eta²_H = 0.016). No sector differs from the rest after Holm
   correction. Reweighting the scanned companies to the index's size and sector mix leaves the overall
   median at 4 and moves two sector medians by half an issue.
6. **One modelled difference holds up: Financials home pages have about half the detected issues of
   Industrials.** In a negative binomial model with size, sector and consent dialogs (n = 347), the
   incidence rate ratio is 0.54 (0.35–0.82; Holm-adjusted p = 0.04). It stays between 0.50 and 0.62,
   with every CI below 1, in all four robustness checks: no pages with a dialog covering the first
   screen, no outliers, IPW weighting, and extra page-size and redirect controls. Size (1.05 per doubling,
   0.96–1.15), having a consent dialog (1.29, 0.96–1.74) and a dialog covering the screen (0.79,
   0.54–1.17) have no clear association in any specification. *Choice:* the comparison is with
   Industrials, the largest sector. Compared with all other sectors pooled, Financials is not
   significantly different (Mann–Whitney, Holm-adjusted p = 0.57).
7. **Detected issues and past returns are unrelated in this snapshot.** Spearman rho = 0.04 (−0.06 to
   0.15, n = 357), and no sector shows a correlation after Holm correction. *Not a backtest. Issues were
   measured after the returns (look-ahead bias). This snapshot is the baseline for forward tests.* No
   trading strategy or "alpha" is implied.

## Figures

![Bar chart of companies by number of detected issues, in bins that double in width.](figures/2026-12-issues-distribution.png)

*Alt text:* Bar chart of 358 scanned companies by detected issues on the home page, in bins that double in
width (0, 1, 2–3, 4–7, … 256+). The tallest bars are 0 issues (72 companies), 4–7 (67) and 8–15 (68).
Counts fall to 43 for 16–31, 11 for 32–63, 4 for 64–127 and 1 for 256 or more. The median is 4 and the
IQR is 1–11.

![Dot plot of median detected issues per sector with 95% confidence intervals.](figures/2026-12-sector-medians.png)

*Alt text:* Dot plot of the median detected issues for each of 11 sectors, with 95% bootstrap CIs, sorted
from Materials (7, CI 1–14) at the top to Energy (1, CI 0–9) at the bottom. A dashed line marks the
all-sector median of 4. Every sector's interval overlaps the line, and Financials (3, CI 2–4) has the
narrowest interval. Values are printed beside each row.

![Stacked bars showing the share of companies scanned, blocked or otherwise not measured, by sector and by market-cap quintile.](figures/2026-12-coverage.png)

*Alt text:* Two panels of 100% stacked horizontal bars. Each bar splits companies into scanned (solid
blue), blocked (hatched orange) and other not measured (aqua), with percentages printed in the
segments. By sector, the scanned share ranges from 82% in Consumer Staples to 50% in Consumer
Discretionary, where 31% were blocked. By market-cap quintile, the scanned share is 76–78% in the two
smallest fifths and 66–71% in the three largest.

## Choices that affect results

- **Reference sector.** Industrials is the reference in both models, so finding 6 depends on it (see
  finding 6).
- **Market cap** enters as log2, so effects are per doubling.
- **Standard errors** are HC1 throughout.
- **Missing consent data.** Pages without a consent measurement (11 companies) are left out of the models.
- **IPW weights** come from the size + sector logit and are clipped at the 1st/99th percentiles
  (1.18–2.10). The weighted model fixes the dispersion at the unweighted estimate.
- **Outliers** are pages above Q3 + 3 × IQR (41 issues): 13 companies, 12 of them in the model sample.
- **Median CIs** use the percentile bootstrap (10,000 resamples, seed 20261210). With small sectors the
  bounds are coarse (whole numbers) and can move by a few issues.
- **No CI for the Kruskal–Wallis effect size**, because a bootstrap CI for it is biased upward.
- **Changes from `docs/analysis-plan.md`.** 1-year return is not a model control, because returns are
  descriptive only here. Page size and cross-domain redirects appear as robustness check (d), not in the
  main model.
- **Top rules** come from the new `data/processed/rules-2026-12.csv`. The snapshot CSV has columns only
  for a fixed list of rules, which leaves out the most common one.

## Limitations

- **Home page only, one day, one location.** Pages were loaded once from India, and sites can serve
  different content by region. Inner pages, forms and logged-in flows were not checked.
- **Missing companies.** Blocked and unmeasured companies differ from scanned ones in sector and possibly
  size. Weighting adjusts only for those two variables; anything else that drives both blocking and
  accessibility remains, which is why the bounds in finding 3 are wide.
- **Consent dialogs.** 48% of the 347 scanned companies with a consent measurement showed a cookie or
  consent dialog, and on 15% it covered at least half of the first screen. axe checks the page as loaded, dialog included. The models control for
  this, and the screenshot checks show that it can hide or mask content.
- **Automated checks find only part of WCAG.** axe-core detects a subset of failures and cannot judge
  things such as keyboard flow, meaningful alt text or reading order. Zero detected issues does not mean
  the page is accessible.
- **Detected issues are not non-compliance.** These counts are indicators, not legal or conformance
  findings, and no company is described here as accessible, inaccessible or non-compliant.
- **Returns are descriptive and measured with look-ahead.** They say nothing about future performance.
