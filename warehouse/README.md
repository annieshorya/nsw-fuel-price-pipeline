# Warehouse & BI layer — Snowflake + Power BI

**My individual extension (2026)** of the team COMP5339 pipeline in this repo.
The course version stored data in DuckDB (Stage 1) and a JSON file (Stage 2).
This layer moves it into **Snowflake** with a raw → staging → marts design,
automated data-quality tests, and a **Power BI** dashboard on top.

```mermaid
flowchart LR
  A["FuelCheck API<br/>(publisher.py snapshot CSV)"] --> S[("Snowflake stage<br/>RAW.LANDING")]
  H["NSW monthly price history<br/>(XLSX saved as CSV)"] --> S
  S -- "COPY INTO" --> R["RAW<br/>text tables + load metadata"]
  R -- "dbt build --target snowflake" --> ST["STAGING views<br/>typed, de-duplicated,<br/>bad rows labelled"]
  ST --> M["MARTS<br/>star schema"]
  ST --> Q["dbt tests + 05 findings"]
  M --> P["Power BI dashboard<br/>(read-only role + token)"]
```

## Run order

| Step | File | What it does |
|---|---|---|
| 1 | `snowflake/01_setup.sql` | XS warehouse (auto-suspend 60s), `FUEL_DB`, schemas `RAW` / `STAGING` / `MARTS` |
| 2 | *Snowsight upload* | Upload CSVs to stage `RAW.LANDING` (see below) |
| 3 | `snowflake/02_load_raw.sql` | File format, stage, raw tables, `COPY INTO` |
| 4 | `dbt build --target snowflake` | Staging views + marts + dbt tests (see [Run dbt on Snowflake](#run-dbt-on-snowflake)) |
| 5 | `snowflake/05_data_quality_checks.sql` | Extra checks + findings (all should PASS) |
| 6 | `snowflake/06_powerbi_access.sql` | `BI_READER` role + programmatic access token for Power BI |

Re-run steps 3 → 5 whenever new files are added. `COPY INTO` skips files it has already loaded.

`snowflake/03_staging.sql` and `04_marts.sql` are the original hand-run versions of step 4. dbt now builds
the same objects (same names and columns, plus a few extras), so they are kept for reference only.

## Run dbt on Snowflake

The dbt project in [`../dbt/fuel_dbt/`](../dbt/fuel_dbt/) runs on both warehouses. Adapter differences
(safe casts, regexes) live in its `macros/` via `adapter.dispatch`; the price-history models
(`models/*/history/`) are Snowflake-only because only Snowflake has `RAW.PRICE_HISTORY`.

1. **Key-pair auth** (new accounts force MFA on password sign-in, which dbt can't answer). Outside the repo:
   ```bash
   openssl genrsa 2048 | openssl pkcs8 -topk8 -v2 des3 -inform PEM -out rsa_key.p8
   openssl rsa -in rsa_key.p8 -pubout -out rsa_key.pub
   ```
   Then in Snowsight: `ALTER USER <you> SET RSA_PUBLIC_KEY='<rsa_key.pub body, no BEGIN/END lines>';`
2. **Environment variables** (PowerShell shown):
   ```powershell
   $env:SNOWFLAKE_ACCOUNT = "<orgname-accountname>"     # Snowsight: account menu > Connect a tool
   $env:SNOWFLAKE_USER = "<LOGIN_NAME>"                 # see note below
   $env:SNOWFLAKE_PRIVATE_KEY_PATH = "C:\keys\rsa_key.p8"
   $env:SNOWFLAKE_PRIVATE_KEY_PASSPHRASE = "<passphrase>"   # omit if the key is unencrypted
   ```
   Role / warehouse / database default to `SYSADMIN` / `FUEL_WH` / `FUEL_DB`.

   **If `dbt debug` says `JWT token is invalid`:** run `DESC USER <name>` and check two rows.
   `RSA_PUBLIC_KEY_FP` must match your key's fingerprint, and `SNOWFLAKE_USER` must be the
   **`LOGIN_NAME`** (on trial accounts this is often your email), not the user's `NAME`. If the
   user's `NAME` is lower case (created with quotes), `ALTER USER` needs the quotes too:
   `ALTER USER "name" SET RSA_PUBLIC_KEY=...`.
3. **Build:**
   ```bash
   pip install dbt-snowflake
   cd dbt/fuel_dbt
   cp profiles.yml.example profiles.yml
   dbt debug --profiles-dir . --target snowflake    # checks the connection
   dbt build --profiles-dir . --target snowflake    # seed + 10 models + 28 tests
   ```

dbt replaces the objects 03/04 created. `DQ_SUMMARY` becomes a table rather than a view, and
`BI_READER`'s future grants in `06` cover the rebuilt tables.

## Setup

1. **Snowflake trial** — sign up at signup.snowflake.com (30 days, no credit card).
   Choose **AWS** and **Asia Pacific (Sydney)**.
2. In Snowsight open a SQL worksheet, paste `01_setup.sql`, run all.
3. Run Part A of `02_load_raw.sql` (creates the stage), then upload files:
   **Catalog → Database Explorer** (older layout: **Data → Databases**) → `FUEL_DB` → `RAW` → Stages → `LANDING` → **+ Files**
   - Always: `stage2-realtime-pipeline/sample-data/fuelPrice_data.csv`
   - Optional (for the trends page): 2–3 recent months from the NSW FuelCheck dataset on data.nsw.gov.au.
     Save the XLSX files in `warehouse/snowflake/data/` (git-ignored) with lower-case names like
     `fuelcheck_pricehistory_aug2026.xlsx`, then convert them (finds the header row even when there are
     title rows above it, and writes dates as `yyyy-mm-dd hh:mm:ss`):
     ```bash
     pip install openpyxl
     python warehouse/snowflake/xlsx_to_csv.py warehouse/snowflake/data warehouse/snowflake/data/*.xlsx
     ```
     Upload the resulting CSVs. Expected columns, in this order:
     `ServiceStationName, Address, Suburb, Postcode, Brand, FuelCode, PriceUpdatedDate, Price`.
     (If you upload with SnowSQL `PUT`, files arrive gzipped as `.csv.gz`; widen the `COPY` patterns to
     `'.*price_?history.*[.]csv([.]gz)?'`.)
4. Run Parts B and C of `02_load_raw.sql`, then `dbt build --target snowflake` (above), then `05` and `06`.
5. Build the dashboard: see [`../powerbi/README.md`](../powerbi/README.md).

## Data model (MARTS)

| Table | Grain | Source |
|---|---|---|
| `DIM_STATION` | one row per station (API station id; `H-…` for history-only stations) | API snapshot + history |
| `DIM_FUEL_TYPE` | one row per fuel code, with `IS_LIQUID_FUEL` so EV charging stays out of c/L averages | hand-mapped |
| `DIM_DATE` | one row per day | generated |
| `FCT_CURRENT_PRICE` | station × fuel (latest price in the snapshot) | API snapshot |
| `FCT_PRICE_CHANGE` | one row per price change | monthly history |
| `FCT_DAILY_PRICE` | station × fuel × day, last known price carried forward | monthly history |
| `DQ_SUMMARY` | rows passed / excluded, by reason | staging |

## Design decisions

- **Stage + `COPY INTO`, all-text raw tables.** A malformed value never blocks a load; typing happens in staging with `TRY_` functions. `COPY` load metadata stops the same file loading twice.
- **Label, don't drop.** Every staging row carries a `dq_issue` (NULL = good). Marts only take good rows, and the counts of excluded rows are reported rather than lost.
- **Stations keyed on the API's station id.** Name + postcode is not unique — e.g. three different "7-Eleven Blacktown" stations share postcode 2148. History files have no id, so they are matched on name + postcode only when exactly one API station fits; the rest are kept as history-only stations.
- **Daily price table.** The history records *changes*, so a plain average over-weights stations that change price often. `FCT_DAILY_PRICE` carries each station's last price forward to one row per day.
- **Cost + access.** XS warehouse with 60s auto-suspend; Power BI uses a read-only role limited to `MARTS`, authenticated by a token instead of a password.

## What the data showed (repo sample snapshot, pulled late May 2025)

- 10,432 price rows · 3,093 stations · 37 brands · 10 fuel types; no rows failed the cleaning rules.
- 758 rows are **EV charging**, almost all priced 0 — kept, but excluded from c/L averages.
- About 13% of liquid-fuel prices hadn't been updated for 30+ days (LPG and E85 far more often than U91/E10).
- 2 stations reported the **same price on 3+ fuel types at the same second** (e.g. 111.1 c/L on U91, E10, P95 and diesel) — flagged as suspected placeholders.
- 95 name + postcode combinations belong to more than one station, which is why stations are keyed on the API id.

## Improvements over the course version

- Stage 1 ran `drop_duplicates()` on the last monthly file only, not the combined data — de-duplication now happens across all files in staging.
- API credentials moved out of the code into `.env` (see `stage2-realtime-pipeline/.env.example`).

## Related layers in this repo

- **PostgreSQL + dbt** (`warehouse/postgres/`, `../dbt/fuel_dbt/`): the same raw → staging → marts design
  running locally in Docker. The same dbt project also targets Snowflake (`--target snowflake`).
- **Orchestration** (`../orchestration/airflow/`): hourly extract → load → `dbt build` DAG (work in progress).
- **Cloud ingestion** (`../cloud/aws/`): Lambda → S3 raw zone, which a Snowflake external stage can read (work in progress).

## Next steps

- Run `dbt build --target snowflake` against the trial account and record the results here.
- Switch to incremental loads (Snowpipe from the S3 raw zone, incremental dbt models).
