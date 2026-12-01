# Increment 6, step 2: MAST date range and monthly product counts

## Method

The inventory is split into the two simple read-only stages requested:

1. [`discover-mast-date-range.py`](../../../scripts/discover-mast-date-range.py) pages through matching **observation metadata only**. It finds the earliest/latest exposure-start dates and records observation counts by exposure month. It does not ask for product lists or download files.
2. [`count-mast-month.py`](../../../scripts/count-mast-month.py) accepts one `YYYY-MM` exposure month, gets that month's observation rows, looks up their product metadata in small batches, selects `_cal.fits`, and deduplicates by `dataURI`. It does not download FITS, call Horizons, assess image quality or write to R2.

Both scripts record query criteria, versions, page/batch results, progress, monthly outputs and reconciliation. A month is counted by **exposure start** (`t_min`, UTC MJD); it is not grouped by public-release date. MAST pages may include the exact start of the following month due to endpoint semantics, so the monthly script locally assigns only the half-open interval `[month start, next month start)`.

## Verified date range

The complete range scan ran on 2026-11-27 with Astroquery 0.4.11, Astropy 8.0.3 and 5,000 rows per page. Criteria: `obs_collection=JWST`, `instrument_name=NIRCAM*`, `dataproduct_type=image`, `intentType=science`, `dataRights=PUBLIC`.

- MAST reported **61,550 observations**; all 13 pages were read and reconciled to 61,550 unique MAST observation groups and 61,550 unique `obs_id` values.
- For exposure-start dates, the range is **2022-02-02 through 2026-11-24**. Of 61,550 rows, 9,042 have no `t_min`; the per-month exposure-date counts sum to 52,508.
- MAST `t_obs_release` values range from **2022-07-13 through 2026-11-25**; 9,042 rows also lack this field. This is an observation release date, not a verified first-public-download timestamp for each product.
- The complete observation counts per month are in [`date-range/20261127T190622.759766Z/summary.json`](date-range/20261127T190622.759766Z/summary.json), including both exposure-start and release-date groupings. Raw normalized observation rows and their SHA-256 are alongside it.

This confirms the range of dated public NIRCam science-image observations. A calibrated product in the first and latest exposure month was also verified below. The monthly product counts still need to be run for the intermediate months.

## Monthly product-count runs completed

The full exposure-month product ledger is [`monthly-product-counts.csv`](monthly-product-counts.csv); it records summary paths, candidate digests, observation counts, unique `_cal.fits` URI counts, duplicate rows and MAST-listed bytes for every month.

| Exposure month | Observations | Unique `_cal.fits` dataURIs | Duplicate rows | MAST-listed FITS bytes |
|---|---:|---:|---:|---:|
| 2022-02 | 1,880 | 2,065 | 0 | 242,187,206,400 |
| 2022-03 | 154 | 1,863 | 0 | 208,651,294,080 |
| 2022-04 | 325 | 5,628 | 0 | 652,519,828,800 |
| 2022-05 | 563 | 4,313 | 0 | 469,579,265,280 |
| 2022-06 | 365 | 4,492 | 0 | 524,552,711,040 |
| 2022-07 | 451 | 8,369 | 312 | 948,259,575,360 |
| 2022-08 | 364 | 7,224 | 40 | 777,498,765,120 |
| 2022-09 | 794 | 10,175 | 480 | 1,108,223,242,560 |
| 2022-10 | 282 | 7,555 | 72 | 835,831,419,840 |
| 2022-11 | 229 | 7,470 | 7 | 847,821,764,160 |
| 2022-12 | 203 | 8,689 | 0 | 1,014,305,811,840 |
| 2023-01 | 414 | 10,483 | 2,080 | 1,190,070,872,640 |
| 2026-11 | 1,167 | 1,678 | 0 | 197,290,736,640 |

The 12 consecutive months from 2022-02 through 2023-01 total **6,024 observations and 78,326 unique `_cal.fits` product URIs**. MAST-listed FITS sizes sum to **8,819,501,757,120 bytes (~8.82 TB)** for that year; those FITS files were not downloaded, and those source bytes are not Cloudflare catalog storage. The full ledger now contains **392,031 unique calibrated-product URIs over 58 dated exposure months** from 2022-02 through 2026-11. It was reconciled against complete summaries and candidate-file digests for each month.

Each monthly output contains normalized observations, the unique product URI list with metadata, a progress record and a summary with digests. For example, February evidence is in [`monthly/2022-02/20261127T191011.640554Z/summary.json`](monthly/2022-02/20261127T191011.640554Z/summary.json), March in [`monthly/2022-03/20261127T193403.731615Z/summary.json`](monthly/2022-03/20261127T193403.731615Z/summary.json), and the latest November 2026 run is in [`monthly/2026-11/20261129T055738.430950Z/summary.json`](monthly/2026-11/20261129T055738.430950Z/summary.json). The CSV ledger links the selected complete summary for every month.

## Remaining census limitations

The monthly ledger is complete for **dated exposure-start months**, but it is not a count of every archive product. The observation scan found 9,042 rows without `t_min`; their associated products remain an undated cohort and are excluded from the 58 monthly totals. Product counts grouped by `t_obs_release` have also not been established. Treat 392,031 as the complete monthly candidate population for dated exposure months, not the total MAST archive population across all date bases.

The per-month requests are slower than the observation-only range scan because each page of observations needs associated product metadata from MAST. The month script batches those metadata lookups and writes page/batch progress. It never retrieves the FITS bytes. For the verified examples, 1,880 observations mapped to 2,065 unique calibrated-product URIs in February; 1,101 mapped to 1,418 in November. FITS validation and image rendering have not been run for this inventory.

## Commands

From the repository root, with the pinned astronomy environment and MAST network access:

```powershell
.venv\Scripts\python.exe scripts/discover-mast-date-range.py --page-size 5000 --timeout-seconds 90
.venv\Scripts\python.exe scripts/count-mast-month.py --month 2022-02 --page-size 250 --product-batch-size 100 --timeout-seconds 90
.venv\Scripts\python.exe scripts/count-mast-month.py --month 2026-11 --page-size 1000 --product-batch-size 500 --timeout-seconds 90
```

The date-range command completed and reconciled all pages. The monthly commands produced complete inventories for all 58 dated exposure months. The table above gives representative early and latest-month rows; use the CSV ledger for all monthly counts. Only output folders with `summary.json` and `complete: true` are finished results.

Astroquery's [MAST observation API](https://astroquery.readthedocs.io/en/stable/api/astroquery.mast.ObservationsClass.html) documents `pagesize`/`page`; its [MAST search guide](https://astroquery.readthedocs.io/en/stable/mast/mast_missions.html) documents associated product-list lookup.

## Superseded attempt

[`inventory-mast-candidates.py`](../../../scripts/inventory-mast-candidates.py) was an all-at-once prototype that enumerated associated products while scanning the whole archive. It was slow and is now explicitly marked experimental. Its partial runs remain in the `run-*` directories for traceability; they are not complete inventory results and should not be reused.
