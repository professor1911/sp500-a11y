# sp500-a11y

A one-time snapshot (December 2026) of automated accessibility checks of S&P 500
company home pages, collected as alternative data. It is not maintained as a series:
no further scans are planned. The code is open and can be re-run by anyone to make
their own snapshot (see Reproduce).

## Key findings (snapshot 2026-12)

Automated WCAG A/AA checks (axe-core, via [a11ymend](https://github.com/professor1911/a11ymend)) of each
company's home page on 2026-12-10. Unit: the company. Details, uncertainty and limitations:
[reports/analysis-2026-12.md](reports/analysis-2026-12.md).

- **Coverage:** 358 of 500 home pages were measured. 28% could not be, and they are not a random subset:
  coverage runs from 50% (Consumer Discretionary) to 82% (Consumer Staples).
- **Typical page:** median 4 detected issues (IQR 1–11). 20% of scanned companies (72 of 358) have none.
- **Serious or critical issues:** at least one on 80% (95% CI 75–84%) of measured companies. Across all 500
  the share lies between 57% and 85%, depending on the unmeasured companies.
- **Most common rules:** accessible name doesn't match the visible label 41% of companies, colour contrast
  30%, links without a name 23%, images without alt text 17%, small touch targets 15%.
- **Robustness to the most common rule:** without `label-content-name-mismatch`, the median is 3, 31% of
  scanned companies have no detected issue, and 68% (63–73%) have a serious or critical issue (bounds over
  all 500: 49–77%). The headline holds only partly.
- **Sectors, size, consent dialogs:** sectors differ little (Kruskal–Wallis p = 0.11, eta²_H = 0.016).
  Neither market cap nor consent dialogs show a clear association with issue counts.
- **Returns:** no relationship with the past year's return (Spearman rho = 0.04, 95% CI −0.06 to 0.15).
  This is not a backtest: issues were measured after the returns, so it says nothing about future returns.

Detected issues are indicators, not findings of non-compliance. Results are reported by sector and in
aggregate only.

## Question

Do automatically detectable accessibility issues on S&P 500 home pages differ
across sectors, firm size and recent stock performance? This repository builds a
one-time dataset (scanned 2026-12-10) and analyses it in
[reports/analysis-2026-12.md](reports/analysis-2026-12.md).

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
| `data/websites/overrides.csv` | hand-set home pages, one reason per row; reused by every snapshot | manual (see Home-page rule) | |
| `data/scan/<month>/` | input URL → ticker map, robots.txt decisions, per-attempt settings and page ledger (order, lane, times, pauses) | this pipeline | scan date |
| `data/processed/snapshot-<month>.csv` | **the dataset**: one row per ticker, issue counts only | a11ymend reports | scan date |
| `data/processed/attempts-<month>.csv` | one row per ticker and attempt (both attempts kept) | a11ymend reports | both days |
| `reports/quality-<month>.md` | data quality report | | |
| `data/processed/rules-<month>.csv` | issues per scanned ticker and axe rule, every rule (long format; counts, impact, WCAG criteria only) | a11ymend reports | scan date |
| `reports/analysis-<month>.md` | one-page analysis summary (findings, choices, limitations) | | |
| `reports/analysis-<month>-tables.md`, `-results.json`, `figures/` | every table and figure behind the summary | | |
| `data/raw/<month>/` | gzipped raw a11ymend JSON reports and page probes. **Not in git** (see Raw data) | | |

Folders and files are named by the scan's month (`2026-12`). Scripts never
overwrite an existing output, so a re-run on another date adds new folders beside
these and leaves the December 2026 data untouched.

### Snapshot columns

- Identity: `ticker`, `company_id` (SEC CIK; share classes share it), `primary_ticker`
  (one ticker per company, alphabetically first; the company-level analysis keeps
  only these rows), `company`, `gics_sector`, `gics_sub_industry`.
- Page: `url` (input home page), `final_url` (after redirects), `cross_domain_redirect`
  (the page ended on a different registrable domain, e.g. visa.com to visa.co.in; a move to a
  subdomain such as pg.com to us.pg.com does not count; flagged, not dropped).
- Status: `status` is one of `scanned`, `suspect_blocked`, `failed` or `skipped`.
  `status_code` is a11ymend's error code (for example `NAVIGATION_FAILED`) or
  `NO_WEBSITE`, `ROBOTS_DISALLOWED`, `ROBOTS_UNREACHABLE`, `NOT_HTML`.
  `error_detail` gives a finer reason for failures: `HTTP_403`, `TIMEOUT`, `DNS`,
  `TLS`, `CONNECTION`, `CSP` and so on.
- Blocking and attempts: `blocked_type` is `http_403`, `http_429`, `challenge_page` (a bot
  challenge was loaded instead of the home page) or `none`. `attempt_count` is 0 (not attempted),
  1, or 2 (retried). `retry_gap_minutes` is the time from the end of the first attempt to
  the start of the retry (at least 120). Status, counts and times come from the last attempt;
  `attempt1_status`, `attempt1_blocked_type`, `attempt1_error_detail` and `attempt1_scan_started_at`
  keep the first. The attempts file has every attempt in full.
- Counts (only when `status = scanned`; blank otherwise, never zero):
  `total_issues`, `critical_issues`, `serious_issues`, `moderate_issues`,
  `minor_issues`, `rule_<id>` for a fixed list of common axe rules, `other_rule_issues`,
  `rules_violated`, `needs_review` (axe "incomplete" results that need a person to check).
  An issue is one element failing one rule.
- Quality flags: `duplicate_url`, `share_class_duplicate`, `suspect_reason`,
  `consent_banner_visible` (a known consent-tool selector is visible), `probe_element_count`, `robots_status`.
- Consent dialogs (only for `status = scanned`): `consent_dialog_present` (a visible dialog,
  `aria-modal` element, `<dialog open>` or fixed/sticky layer whose text mentions "cookie" or
  "consent", including inside shadow DOM), `consent_dialog_viewport_share` (share of an 8×5 grid of
  points on the first 1280×800 screen where the topmost element is that dialog or a full-screen
  backdrop shown with it), `consent_dialog_covers_viewport` (share ≥ 0.5), and `consent_probe_at`.
- Conditions: `scan_date` (snapshot date), `scan_started_at`, `scan_finished_at` (per site and
  attempt, UTC), `duration_ms`, `a11ymend_version`, `axe_version`, `playwright_version`,
  `chromium_version`, `node_version`, `rule_tags`, `user_agent`, `viewport`.

## Method

1. **Universe.** The constituents table is read from Wikipedia on the retrieval date.
   `company_id` is the SEC CIK.
2. **Websites.** yfinance's `website` field is reduced to the home page:
   https, lower-case host, no path, query or port. Tickers without a usable value
   go to `<date>-missing.csv`. Hand-set values live in `overrides.csv` (marked
   `source=override`), each with a one-line reason. Nothing is guessed.

   **Home-page rule.** Each company is scanned at its main public home page: the root
   of its primary corporate domain. Investor-relations sites and subdomains (`ir.`,
   `investor(s).`, `*investor.com`) and corporate subdomains (`corporate.`) are never
   used; when yfinance gives one, `overrides.csv` replaces it with the root of the
   primary domain. Where that domain redirects (for example to a consumer brand or a
   country site), the redirect is followed and flagged, not overridden. Every snapshot
   reuses `overrides.csv`; changes to it are committed with a reason.
3. **Market data.** Market cap is Yahoo's current `marketCap`, retrieved on the
   scan date. The 1-year return is from adjusted closes: the last close on or
   before the scan date, against the last close on or before the same date one
   year earlier.
4. **robots.txt.** Each home page's `/robots.txt` is checked for the a11ymend
   user-agent token, following RFC 9309. Disallowed pages are not scanned
   (`skipped`, `ROBOTS_DISALLOWED`). If robots.txt answers with a 5xx error or not
   at all, the page is also not scanned (`ROBOTS_UNREACHABLE`). A 4xx answer
   counts as "no rules".
5. **Scan, paced.** a11ymend scans only the home pages. To keep the load on each site
   small, the scan runs one a11ymend process per page, in two lanes (at most two sites
   loading at once), with a random 3–8 s pause after every page load in each lane.
   a11ymend has no delay option, so the pacing lives in `src/scan.py`, and a11ymend
   runs unmodified. Page order is shuffled with a fixed seed, so scan time is not tied
   to alphabetical order or sector. Settings: `--timeout 45000`, `--fail-on none`,
   default rules (WCAG 2.0/2.1/2.2 A and AA tags; not `--strict`).
6. **Two attempts.** Attempt 1 runs on the snapshot date. Every page that failed
   (HTTP 403 and 429 as well as timeouts and connection errors) gets exactly one more
   try in attempt 2, with the same pacing and User-Agent, and never less than 2 hours
   after that page's first attempt finished. `scan.py` refuses to start attempt 2 earlier
   and also waits per page; `flatten.py` stops if any retry was inside the gap. The gap
   is recorded per row (`retry_gap_minutes`). Both attempts are kept. The
   User-Agent is never changed and no blocking is bypassed: a page that stays blocked
   is recorded as blocked.
7. **Same conditions for every site.** Headless Chromium from the locked
   Playwright, viewport 1280×800, and a11ymend's own User-Agent
   (`a11ymend/<version> (+https://github.com/professor1911/a11ymend)`). The
   timestamp of each site is recorded.
8. **Probe for distorted pages.** After a page is scanned, and after a pause, `scanner/probe.mjs`
   loads it once more under the same conditions. It records the title,
   element count, the start of the body text, and whether a known consent banner
   is visible. A page is marked `suspect_blocked` instead of `scanned` when its
   title, or the body of a short page, matches a bot-challenge phrase ("Just a
   moment", "Access Denied", "Attention Required", "verify you are human" and
   similar), when it has fewer than 30 elements, or when it shows fewer than 100
   characters of visible text when loading finishes (`empty_render`: the content had not
   rendered yet, and axe skips hidden content, so the page would look issue-free). Its
   issue counts are left blank.
9. **Joining back to tickers.** a11ymend's v2 report keeps the input URL in
   `pages[].url` and adds `pages[].finalUrl` only after a redirect. Rows join on
   the input URL through `data/scan/<month>/targets.csv`. The flatten step stops
   if a report does not contain exactly its input URL, if attempt 1 does not cover
   exactly the robots-allowed pages, or if attempt 2 does not cover exactly the pages
   that failed in attempt 1.
   Share-class tickers share one URL, so that URL is scanned once and both
   tickers get the result.

## Snapshot revisions

- **2026-12, rebuilt 2026-12-10.** After a screenshot check of zero-issue pages, two rules were
  added and the dataset and quality report rebuilt from the same raw reports (scan settings
  unchanged): the `empty_render` rule (scanned pages with under 100 characters of visible text
  become `suspect_blocked`), and consent-dialog detection. The original probe of 2026-12 had no
  dialog detection, so every scanned page was loaded once more for it (`src/consent_probe.py`,
  same User-Agent, viewport and pacing; times in `data/scan/2026-12/consent-probe.json` and per
  row in `consent_probe_at`). Pages whose load failed in that pass (a cluster of timeouts and DNS
  errors between 23:00 and 23:35 IST, pointing to the local connection) were loaded once more
  with the same settings (`--pass 2`); both passes are kept and a page's first successful load
  is used. `scanner/probe.mjs` now records dialogs during the scan, so a re-run needs no re-probe.

## Re-running

There is one snapshot, December 2026, and no further scans are planned. Anyone can
re-run the pipeline (see Reproduce) to make their own snapshot on another date; it is
written to new dated folders. Points to know before comparing a re-run with 2026-12:

- **Wait for visible content to settle before running axe.** a11ymend 0.2.0 runs axe when
  the page's `load` event fires, so pages that render their content later are measured
  nearly empty (caught as `empty_render`, but not measured). A re-run that waits for
  content to settle (for example with a later scanner version) will measure more pages,
  and its counts are not directly comparable with 2026-12. Record the scanner version
  (each row's `a11ymend_version` does this).
- **Location, date and site changes.** Sites change, and some serve different pages by
  visitor location (see Limitations), so differences between runs are not all changes in
  accessibility.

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
uv run python src/scan.py      --date $D               # attempt 1, same day as market.py
# at least 2 hours after attempt 1 finished:
uv run python src/scan.py      --date $D --attempt 2   # retries every page that failed, once
# snapshot 2026-12 only (dialog detection came after its scan); a re-run skips this:
#   uv run python src/consent_probe.py --date 2026-12-10            # needs a first flatten.py run
#   uv run python src/consent_probe.py --date 2026-12-10 --pass 2   # pages whose load failed
uv run python src/flatten.py   --date $D
uv run python src/quality.py   --date $D
uv run python src/rules.py     --date $D   # per-rule long file
uv run python src/analysis/run.py --date $D   # tables, results JSON, figures (seeded)
# notebook: cd notebooks && uv run jupyter nbconvert --to notebook --execute --inplace analysis-2026-12.ipynb

uv run pytest
```

If `websites.py` has already written its output, delete `data/websites/$D.csv`
and `$D-missing.csv` (not the `-yfinance.json` cache) and run it again to apply
new overrides.

`scan.py` runs a11ymend from the locked install, once per page. Each run is equivalent to
`npx a11ymend scan <url> --fail-on none --timeout 45000 --output <host>.json` inside `scanner/`.
An interrupted attempt resumes: pages with a report are not scanned again.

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
- **The probe is a second page load,** a few seconds after the scan. It can differ
  from what a11ymend saw.
- **Scan location: India.** The snapshot was scanned from India. Some sites redirect or
  change content by visitor location (for example visa.com to visa.co.in, or hasbro.com to an Indian "where to buy"
  page), so for those companies the dataset measures the version of the home page shown
  to visitors in India, not the US one. Redirects are followed, not overridden;
  `final_url` and `cross_domain_redirect` show where each page ended up.
- **Blocked sites are not missing at random.** Sites that refuse automated clients
  may differ in size or sector. The quality report compares blocked and scanned
  companies; analyses should account for this.
- **Websites come from Yahoo Finance** and can be outdated or point to a parent or
  investor site.
- **Issue counts depend on page size.** A long page has more elements that can fail.

## Ethics

- Only home pages are requested: one scan load and one probe load per site, at most
  two sites at a time with random pauses, at most one retry (at least 2 hours later), and
  robots.txt is respected. Blocks are respected too: the User-Agent is never changed
  and no protection is bypassed.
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
