# Data

Data sources, as-of semantics, publication delays, revisions, and schema
for the CAISO project.

## 1. Target ISO

**CAISO**, **TH_SP15** trading hub (Southern California, LA basin),
canonical OASIS pnode `TH_SP15_GEN-APND`. Decision logged in
[DECISIONS.md](DECISIONS.md).

**Available data window:** 2023-03-01 → today (~38 months). CAISO's
public OASIS API has a rolling ~39-month retention; older data is not
exposed via the unauthenticated API. CAISO's [Historical OASIS Data
Downloader](https://oasis-bulk.caiso.com/) (Requester-Pays S3, launched
November 2025) carries the full archive back to ~2009 but is deferred —
see DECISIONS.md.

## 2. Sources

### 2.1 CAISO

- **RTM RTD LMPs (Real-Time Dispatch, 5-min)** — the dispatch-resolution
  price stream. OASIS query: `PRC_INTVL_LMP` with `market_run_id=RTM`.
  Source: OASIS via `gridstatus.CAISO`. Cached as 30-day parquet chunks
  under `data/raw/caiso/rtd/<pnode>/<chunk_start>.parquet`.
- **DAM LMPs (Day-Ahead Market, hourly)** — cleared the day before for
  next-day delivery. OASIS query: `PRC_LMP` with `market_run_id=DAM`.
  Pulled for context features and DAM/RTM spread analysis. Cached under
  `data/raw/caiso/dam/<pnode>/<chunk_start>.parquet`.
- **System load actual (5-min)** — published with lag.
- **Day-ahead system load forecast** — vintaged forecasts, available
  pre-decision. CAISO publishes these in archived form, unlike ERCOT.
- **Solar / wind generation, actual + forecast** — by region.
- **Ancillary services prices** (RegUp, RegDown, Spin, NonSpin) — out
  of scope; cache them speculatively only after a decision-rule
  trigger says so.

**OASIS is materially slower than ERCOT's API.** 30-day-per-request
windows, frequent 5xx errors under load, noticeable rate-limit
back-pressure. The fetcher in `src/data/caiso.py` chunks pulls + caches
to parquet from day one. Budget ~40 minutes for the full ~38-month
backfill (DAM + RTM, one node).

### 2.2 EIA-930

CAISO respondent code: `CISO`. Coverage starts 2018. Provides hourly
demand actuals + forecasts and generation by fuel mix. Same fetcher
as the ERCOT reference (`src/data/eia930.py`), respondent argument
swapped to `CISO`.

### 2.3 Weather

- **NOAA HRRR** — anonymous S3 (`s3://noaa-hrrr-bdp-pds`). California
  bbox; same `src/data/hrrr.py` pattern as ERCOT, just different
  geographic clipping.
- **ERA5 reanalysis** — historical only, post-hoc. Useful as
  ground-truth for validation; never use as a feature at inference time.

## 3. Publication delays (the leakage landmine)

For every feature used at time *t*, only values with effective timestamp
≤ *t − d* are admissible, where *d* is the publication delay. Record *d*
explicitly per feature in `configs/features.yaml` (to be created when
features are added).

Starter table (verify against current CAISO documentation before use):

| Feature                          | Granularity | Publication delay (approx) |
|----------------------------------|-------------|----------------------------|
| CAISO RTM RTD LMP                | 5 min       | ~5–15 min after interval   |
| CAISO RTM FMM LMP                | 15 min      | ~15–30 min after interval  |
| CAISO DAM LMP                    | hourly      | available ~13:00 PT D−1    |
| CAISO system load actual         | 5 min       | ~5–15 min                  |
| CAISO DA load forecast           | hourly      | available ~D−1 morning     |
| EIA-930 demand                   | hourly      | ~next-hour publication     |
| Weather HRRR forecast            | hourly      | issued every 1h, 18h horizon |
| ERA5 reanalysis                  | hourly      | several days to months     |

**Do not trust this table blindly.** Verify against source documentation
when the feature lands.

## 4. Revisions

ISO data is revised post-hoc. Prices can be restated during settlement;
renewable "actuals" often differ between first publication and the final
archived value.

- Store each feed with an **as-of** timestamp: when was this value first
  published? Pull from the archival feed if available; otherwise snapshot
  on ingest and never overwrite.
- Training features at time *t* must use the version that was public at
  *t − d*, not the final revised value in today's archive.
- If as-of history is not available for a source, document the limitation
  in [FINDINGS.md](FINDINGS.md) and treat any result that depends on that
  feature as an upper bound (optimistic).

## 5. Storage layout

- `data/raw/` — exactly as downloaded. Never edited. Filename includes source
  and download date: `caiso_rtd_lmp_TH_SP15_2018_asof_20260427.parquet`.
- `data/interim/` — parsed, schema-normalized, but not feature-engineered.
  Parquet format.
- `data/processed/` — feature sets ready for modeling, one parquet per
  experiment/config.

## 6. Time zone discipline

- All data stored in UTC internally. Convert to local tz
  (America/Los_Angeles for CAISO) only for presentation.
- DST transitions are a real bug source in ISO data (missing and duplicate
  hours). Validate every new feed against expected row count per day.

## 7. Schema conventions

Processed feature tables use:

- `timestamp_utc`: tz-aware UTC timestamp, interval *start*.
- `node`: settlement point / node identifier (`TH_SP15`, etc.).
- Feature columns: snake_case, suffixed with horizon when applicable
  (e.g. `load_forecast_h4` = load forecast for 4 hours ahead, as known at
  `timestamp_utc`).
- Target column: `lmp_rtd` (5-min) or `lmp_dam` (hourly).

## 8. Open data questions

- Does CAISO publish an "as-of" archive for DA load forecasts and renewable
  forecasts that lets us reconstruct what was knowable at decision time?
  ERCOT didn't make this easy; CAISO supposedly does, but the gridstatus
  abstraction may flatten vintages — verify before relying on it.
- Does the 5-min RTD price stream have systematic publication-time gaps
  (DST, market events) we need to handle? Empirical answer in
  [FINDINGS.md](FINDINGS.md) once the backfill is in.
- Should we extend the data window via the [Historical OASIS Data
  Downloader](https://oasis-bulk.caiso.com/)? Decided after the floor +
  ceiling number is in — only worth the AWS-account work if the model
  shows clear value above persistence on the public-API window.

## Appendix: data sources reference

### Sources requiring a free key (one-time email signup)

| Source                | Register at                                                  |
|-----------------------|--------------------------------------------------------------|
| EIA Open Data API     | https://www.eia.gov/opendata/register.php                    |
| Copernicus CDS (ERA5) | https://cds.climate.copernicus.eu/how-to-api                 |
| GridStatus.io         | https://www.gridstatus.io/pricing                            |

### Sources with no key required (anonymous HTTPS / S3)

| Source                       | Access                                                |
|------------------------------|-------------------------------------------------------|
| CAISO OASIS                  | `gridstatus.CAISO` (anonymous, public API)            |
| NOAA HRRR forecasts          | `s3://noaa-hrrr-bdp-pds` anonymous                    |
| NOAA GFS forecasts           | `s3://noaa-gfs-bdp-pds` anonymous                     |
| EIA bulk CSVs / ZIPs         | direct HTTPS, no key needed                           |

For anonymous S3, use `aws s3 cp --no-sign-request` or `boto3` with
`config=botocore.UNSIGNED`. No AWS account required.
