# Analysis plan

Written before the analysis of snapshot 2026-12 starts, so the choices below are fixed in advance.

## Unit and sample

- Unit: the company (`primary_ticker = True`; share classes are dropped).
- Main sample: `status = scanned`. Rows with `suspect_blocked`, `failed` or `skipped` carry no counts
  and are not treated as zero.
- Missingness: blocked and other unmeasured companies differ from scanned ones in size and sector
  (see `reports/quality-2026-12.md`). Results are reported for the scanned set, with coverage by
  sector and size alongside, and sensitivity to reweighting the scanned set to the index's
  sector × market-cap-quintile mix.

## Outcomes

- `total_issues` (count; modelled as a count or as log(1 + issues)), the impact counts, and
  selected `rule_*` counts. `needs_review` is reported, not used as an outcome.

## Controls

- Sector (GICS), log market cap, 1-year return (`data/market/2026-12-10.csv`).
- **Consent dialogs:** `consent_dialog_present` and `consent_dialog_covers_viewport` enter as controls,
  because a dialog changes what axe can check (contrast behind an overlay tends to move to
  "needs review") and adds its own elements.
- Page size proxy: `probe_element_count` (log), since longer pages have more elements that can fail.
- Cross-domain / regional redirects: `cross_domain_redirect` as a control (scans run from India).

## Robustness checks

1. **Exclude pages where a consent dialog covers the viewport** (`consent_dialog_covers_viewport = True`)
   and repeat the main results.
2. Exclude cross-domain redirects.
3. Exclude pages with fewer than 100 elements.
4. Reweight to the index's sector × size mix (see Missingness).

## Reporting

By sector and in aggregate only. No ranking or naming of individual companies (see README, Ethics).

## Deviations in the 2026-12 analysis

- 1-year return is not a model control: returns are analysed descriptively only (look-ahead bias).
- Page size (log2 elements) and cross-domain redirects enter as robustness check (d), not the main model.
- Reweighting uses a logit on log2 market cap + sector (inverse probability of being scanned, clipped at the
  1st/99th percentiles), not sector × quintile cells.
- Check 3 (pages under 100 elements) was replaced by excluding outliers above Q3 + 3 × IQR.
