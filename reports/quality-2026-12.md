# Data quality: snapshot 2026-12

Scan date 2026-12-10; a11ymend 0.2.0, axe-core 4.14.1, Chromium 159.0.8154.6.

## Coverage

- Rows (tickers): **503**; companies: **500**
- Tickers with a home page: 503 (100.0%)
- Scanned cleanly: **360** (71.6% of all tickers, 71.6% of those with a home page)
- Companies with at least one scanned ticker: 358 of 500

### Status

| status          |   tickers |
|:----------------|----------:|
| scanned         |       360 |
| failed          |        94 |
| skipped         |        28 |
| suspect_blocked |        21 |

### Failures and skips by code

|                                               |   tickers |
|:----------------------------------------------|----------:|
| ('failed', 'NAVIGATION_FAILED', 'CONNECTION') |         7 |
| ('failed', 'NAVIGATION_FAILED', 'DNS')        |         1 |
| ('failed', 'NAVIGATION_FAILED', 'HTTP_400')   |         1 |
| ('failed', 'NAVIGATION_FAILED', 'HTTP_403')   |        69 |
| ('failed', 'NAVIGATION_FAILED', 'HTTP_429')   |         7 |
| ('failed', 'NAVIGATION_FAILED', 'HTTP_444')   |         1 |
| ('failed', 'NAVIGATION_FAILED', 'OTHER')      |         1 |
| ('failed', 'NAVIGATION_FAILED', 'TIMEOUT')    |         6 |
| ('failed', 'SCAN_FAILED', 'AXE_ERROR')        |         1 |
| ('skipped', 'ROBOTS_DISALLOWED', '')          |         5 |
| ('skipped', 'ROBOTS_UNREACHABLE', '')         |        23 |

### Blocking

`blocked_type` on the last attempt (tickers). `http_403`/`http_429`: the site refused the page; `challenge_page`: a bot challenge was loaded instead of the home page.

| attempt 1      |   challenge_page |   http_403 |   http_429 |   none |   total |
|:---------------|-----------------:|-----------:|-----------:|-------:|--------:|
| challenge_page |                4 |          0 |          0 |      0 |       4 |
| http_403       |                0 |         69 |          0 |      3 |      72 |
| http_429       |                0 |          0 |          7 |      6 |      13 |
| none           |                0 |          0 |          0 |    386 |     386 |
| not attempted  |                0 |          0 |          0 |     28 |      28 |
| total          |                4 |         69 |          7 |    423 |     503 |

Pages retried (at least 2 hours after the first attempt; median gap 359 min): 100; scanned on the retry: 5.

### Coverage by sector (companies)

| gics_sector            |   companies |   scanned |   blocked | coverage   |
|:-----------------------|------------:|----------:|----------:|:-----------|
| Communication Services |          19 |        13 |         2 | 68%        |
| Consumer Discretionary |          48 |        24 |        15 | 50%        |
| Consumer Staples       |          33 |        27 |         1 | 82%        |
| Energy                 |          21 |        17 |         4 | 81%        |
| Financials             |          77 |        54 |         9 | 70%        |
| Health Care            |          59 |        43 |        10 | 73%        |
| Industrials            |          83 |        61 |        11 | 73%        |
| Information Technology |          76 |        53 |        16 | 70%        |
| Materials              |          24 |        19 |         3 | 79%        |
| Real Estate            |          30 |        23 |         6 | 77%        |
| Utilities              |          30 |        24 |         3 | 80%        |

### Coverage by market-cap quintile (companies; 1 = smallest)

|   cap_quintile |   companies |   scanned |   blocked | coverage   |
|---------------:|------------:|----------:|----------:|:-----------|
|              1 |         100 |        76 |        12 | 76%        |
|              2 |         100 |        78 |         9 | 78%        |
|              3 |         100 |        66 |        24 | 66%        |
|              4 |         100 |        71 |        17 | 71%        |
|              5 |         100 |        67 |        18 | 67%        |

### Missingness: blocked vs scanned companies

If blocked companies differ from scanned ones in size, return or sector, analyses of the scanned set are not representative of the index and need weighting or bounds.

| outcome            |   companies |   median market cap ($bn) | share in top cap quintile   | share in bottom cap quintile   | median 1y return   | largest sector               |
|:-------------------|------------:|--------------------------:|:----------------------------|:-------------------------------|:-------------------|:-----------------------------|
| scanned            |         358 |                      41.8 | 19%                         | 21%                            | +13.8%             | Industrials (17%)            |
| blocked            |          80 |                      54.8 | 22%                         | 15%                            | +10.6%             | Information Technology (20%) |
| other not measured |          62 |                      51.6 | 24%                         | 19%                            | +12.3%             | Financials (23%)             |

## Duplicates

Share classes of one company share a `company_id` (SEC CIK) and a home page. Both tickers stay in the CSV; the company-level analysis keeps the row with `primary_ticker` = True.

| ticker   | company_id     | url                             | primary_ticker   |
|:---------|:---------------|:--------------------------------|:-----------------|
| GOOG     | cik-0001652044 | https://abc.xyz/                | True             |
| GOOGL    | cik-0001652044 | https://abc.xyz/                | False            |
| FOX      | cik-0001754301 | https://www.foxcorporation.com/ | True             |
| FOXA     | cik-0001754301 | https://www.foxcorporation.com/ | False            |
| NWS      | cik-0001564708 | https://www.newscorp.com/       | True             |
| NWSA     | cik-0001564708 | https://www.newscorp.com/       | False            |

Tickers sharing a URL but not a company_id: 0.

## Possibly distorted pages

- Marked `suspect_blocked` (challenge text, under 30 elements, or under 100 characters of visible text at load = `empty_render`): **21**

| suspect_reason   |   pages |
|:-----------------|--------:|
| empty_render     |      13 |
| title            |       4 |
| few_elements     |       4 |

- Cross-domain redirects (kept, flagged): 4
- Scanned with a visible consent banner (known selectors): 174 of 360
- Scanned with a consent dialog (structure + text): 165 of 360; covering at least half of the first screen (`consent_dialog_covers_viewport`): **51**; not measured by the re-probe: 12
- Scanned with fewer than 100 elements: 7

## Suspicious zeros

Scanned pages with zero detected issues: **73**. Of these, 30 had a consent dialog (10 covering at least half of the first screen) and 2 had fewer than 100 elements. Zero means no issue was *detected* by the automated rules, not that the page is accessible.

## Distribution and outliers

|       |   total_issues |
|:------|---------------:|
| count |          360   |
| mean  |            8.9 |
| std   |           18.1 |
| min   |            0   |
| 25%   |            1   |
| 50%   |            4   |
| 75%   |           11   |
| max   |          266   |

Upper fence (Q3 + 3 x IQR): 41 issues; pages above it: 13. Outliers are kept; they are listed per ticker only in the local QA file.

## Raw data

Gzipped raw reports and probes: 2.8 MB in `data/raw/2026-12/` (kept out of git because they contain HTML snippets; available on request).
