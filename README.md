# sp500-a11y

Automated accessibility checks of S&P 500 company home pages, collected as
alternative data, one dated snapshot at a time.

## Question

Do automatically detectable accessibility issues on S&P 500 home pages differ
across sectors, firm size and recent stock performance, and how do they change
over time? This repository builds the dataset. The analysis is separate.

## Disclosure

The scanner, [a11ymend](https://github.com/professor1911/a11ymend), is
maintained by the author of this study. The scans use the published npm release
unchanged (version pinned below), with its default WCAG A/AA rules.

## Data

| File | What | Source | Date |
|---|---|---|---|
| `data/universe/<date>.csv` | S&P 500 constituents: ticker, company, GICS sector and sub-industry, SEC CIK, `company_id` | Wikipedia, [List of S&P 500 companies](https://en.wikipedia.org/wiki/List_of_S%26P_500_companies) | retrieval date |
| `data/websites/<date>.csv` | home page per ticker (`https://<host>/`), raw value, source | yfinance `Ticker.info["website"]`, plus `data/websites/overrides.csv` | retrieval date |
| `data/websites/<date>-missing.csv` | tickers without a usable website, to fill by hand | | |
| `data/market/<date>.csv` | market cap and 1-year price return (controls, not a backtest) | yfinance | scan date |
| `data/scan/<month>/` | input URL → ticker map, robots.txt decisions, batch URL lists, timestamped scanner logs, run settings | this pipeline | scan date |
| `data/processed/snapshot-<month>.csv` | **the dataset**: one row per ticker, issue counts only | a11ymend reports | scan date |
| `reports/quality-<month>.md` | data quality report | | |
| `data/raw/<month>/` | gzipped raw a11ymend JSON reports and page probes. **Not in git** (see Raw data) | | |

Snapshot folders are named by month. A re-scan next month adds new folders.
Scripts never overwrite an existing output.

### Snapshot columns

- Identity: `ticker`, `company_id` (SEC CIK; share classes share it), `primary_ticker`
  (one ticker per company, alphabetically first; the company-level analysis keeps
  only these rows), `company`, `gics_sector`, `gics_sub_industry`.
- Page: `url` (input home page), `final_url` (after redirects), `cross_domain_redirect`
  (flagged, not dropped).
- Status: `status` is one of `scanned`, `suspect_blocked`, `failed` or `skipped`.
  `status_code` is a11ymend's error code (for example `NAVIGATION_FAILED`) or
  `NO_WEBSITE`, `ROBOTS_DISALLOWED`, `ROBOTS_UNREACHABLE`, `NOT_HTML`.
  `error_detail` gives a finer reason for failures: `HTTP_403`, `TIMEOUT`, `DNS`,
  `TLS`, `CONNECTION`, `CSP` and so on. `attempts` is 1 or 2.
- Counts (only when `status = scanned`; blank otherwise, never zero):
  `total_issues`, `critical_issues`, `serious_issues`, `moderate_issues`,
  `minor_issues`, `rule_<id>` for a fixed list of common axe rules, `other_rule_issues`,
  `rules_violated`, `needs_review` (axe "incomplete" results that need a person to check).
  An issue is one element failing one rule.
- Quality flags: `duplicate_url`, `share_class_duplicate`, `suspect_reason`,
  `consent_banner_visible`, `probe_element_count`, `robots_status`.
- Conditions: `scan_date`, `scan_started_at`, `scan_finished_at` (per site, UTC),
  `duration_ms`, `batch`, `a11ymend_version`, `axe_version`, `playwright_version`,
  `chromium_version`, `node_version`, `rule_tags`, `user_agent`, `viewport`.

## Method

1. **Universe.** The constituents table is read from Wikipedia on the retrieval date.
   `company_id` is the SEC CIK.
2. **Websites.** yfinance's `website` field is reduced to the home page:
   https, lower-case host, no path, query or port. Tickers without a usable value
   go to `<date>-missing.csv`. Hand-filled values go to `overrides.csv`, marked
   `source=override`. Nothing is guessed.
3. **Market data.** Market cap is Yahoo's current `marketCap`, retrieved on the
   scan date. The 1-year return is from adjusted closes: the last close on or
   before the scan date, against the last close on or before the same date one
   year earlier.
4. **robots.txt.** Each home page's `/robots.txt` is checked for the a11ymend
   user-agent token, following RFC 9309. Disallowed pages are not scanned
   (`skipped`, `ROBOTS_DISALLOWED`). If robots.txt answers with a 5xx error or not
   at all, the page is also not scanned (`ROBOTS_UNREACHABLE`). A 4xx answer
   counts as "no rules".
5. **Scan.** a11ymend scans only the home pages, in batches of at most 100
   (a11ymend's limit is 200). Batch order is shuffled with a fixed seed, so scan
   time is not tied to alphabetical order or sector. Settings: `--concurrency 4`,
   `--timeout 45000`, `--fail-on none`, default rules (WCAG 2.0/2.1/2.2 A and AA
   tags; not `--strict`). Every page that fails gets one more try in a separate
   retry batch.
6. **Same conditions for every site.** Headless Chromium from the locked
   Playwright, viewport 1280×800, and a11ymend's own User-Agent
   (`a11ymend/<version> (+https://github.com/professor1911/a11ymend)`). The
   timestamp of each site is recorded.
7. **Probe for distorted pages.** After each batch, `scanner/probe.mjs` loads
   each scanned page once more under the same conditions. It records the title,
   element count, the start of the body text, and whether a known consent banner
   is visible. A page is marked `suspect_blocked` instead of `scanned` when its
   title, or the body of a short page, matches a bot-challenge phrase ("Just a
   moment", "Access Denied", "Attention Required", "verify you are human" and
   similar), or when it has fewer than 30 elements. Its issue counts are left
   blank.
8. **Joining back to tickers.** a11ymend's v2 report keeps the input URL in
   `pages[].url` and adds `pages[].finalUrl` only after a redirect. Rows join on
   the input URL through `data/scan/<month>/targets.csv`. The flatten step stops
   if any input URL is missing from its batch report or appears twice.
   Share-class tickers share one URL, so that URL is scanned once and both
   tickers get the result.

## Reproduce

Requirements: Python via [uv](https://docs.astral.sh/uv/), Node.js ≥ 20.

```bash
# once
uv sync
cd scanner && npm ci && npx playwright install chromium && cd ..

# a snapshot (run all steps on the scan date)
D=$(date +%F)
uv run python src/universe.py  --date $D
uv run python src/websites.py  --date $D   # then fill data/websites/$D-missing.csv into overrides.csv if needed
uv run python src/market.py    --date $D
uv run python src/scan.py      --date $D
uv run python src/flatten.py   --date $D
uv run python src/quality.py   --date $D

uv run pytest
```

If `websites.py` has already written its output, delete `data/websites/$D.csv`
and `$D-missing.csv` (not the `-yfinance.json` cache) and run it again to apply
new overrides.

`scan.py` runs a11ymend from the locked install. That is equivalent to
`npx a11ymend scan --urls <batch.txt> --concurrency 4 --fail-on none --timeout 45000 --output <batch.json>`
run inside `scanner/`. An interrupted scan resumes: finished batches are kept.

### Pinned scanner toolchain

`scanner/package-lock.json` locks the whole tree. `npm ci` installs exactly this:

| Package | Version |
|---|---|
| a11ymend | 0.2.0 |
| @a11ymend/core, @a11ymend/report | 0.2.0 |
| axe-core | 4.14.1 |
| playwright / playwright-core | 1.65.2 (fixes the Chromium build) |

Every row records the versions that produced it.

## Limitations

- **Home page only.** Other pages, sign-in flows, checkout and documents are not checked.
- **One moment in time.** Sites change daily. A snapshot shows one load of one page on one day.
- **Automated checks find only part of WCAG.** Many success criteria need a person
  (meaningful alt text, keyboard use, screen reader experience). A low count is not
  evidence that a site is accessible.
- **Detected issues are not legal non-compliance.** No count in this dataset says
  whether a company meets the ADA, the EAA or any other law or standard.
- **Consent banners and bot protection distort results.** A cookie banner can hide
  the page or add its own issues. A bot challenge page can be scanned instead of the
  home page. The probe catches common cases, but not all. A11ymend identifies itself,
  so some sites may serve it a different page than they serve people.
- **The probe is a second page load,** a few minutes after the scan. It can differ
  from what a11ymend saw.
- **Websites come from Yahoo Finance** and can be outdated or point to a parent or
  investor site.
- **Issue counts depend on page size.** A long page has more elements that can fail.

## Ethics

- Only home pages are requested: one scan load and one probe load per site, at most
  four sites at a time, and robots.txt is respected.
- a11ymend identifies itself in its User-Agent with a link to its project page.
- Results are reported by sector and in aggregate. This project does not rank
  companies or name individual companies as "inaccessible" or "non-compliant".
  The per-ticker dataset exists so the work can be checked and reproduced, not to
  single companies out.

## Raw data

Raw a11ymend reports and probes are kept gzipped in `data/raw/<month>/`. They are
**not in this repository**, because they contain HTML snippets and page text from
company websites. They are available on request for research use.

## Licences

- Code: MIT (`LICENSE`).
- Derived dataset (`data/processed/`, `reports/`): CC BY 4.0 (`data/LICENSE.md`).
  Raw reports and third-party inputs are excluded. See `data/LICENSE.md`.
