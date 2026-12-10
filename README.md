# NSW Fuel Price Data Pipeline

[![CI](https://github.com/annieshorya/nsw-fuel-price-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/annieshorya/nsw-fuel-price-pipeline/actions/workflows/ci.yml)

End-to-end data pipeline for live NSW fuel prices. It pulls station and price data from the
NSW Government **FuelCheck API** (OAuth2), cleans it, streams it over **MQTT** to a real-time
**Streamlit** map, and lands it in a warehouse (**PostgreSQL** locally, **Snowflake** in the
cloud) with **dbt** models, data-quality tests and a **Power BI** dashboard on top.

It started as a two-stage university project built by a team of five (COMP5339, University of
Sydney, 2025). The warehouse, transformation, orchestration and cloud layers are my own
extension, built in 2026 and still in progress.

```mermaid
flowchart LR
  API["FuelCheck API<br/>(OAuth2)"] --> PUB["publisher.py<br/>clean + publish"]
  PUB -- MQTT --> DASH["Streamlit<br/>live map"]
  API --> CLIENT["ingestion/<br/>fuelcheck_client.py"]
  CLIENT --> PG[("PostgreSQL<br/>raw schema")]
  CLIENT -. "Lambda (WIP)" .-> S3[("S3 raw zone")]
  PG --> DBT["dbt<br/>staging → marts<br/>+ data tests"]
  CSV["snapshot / history CSVs"] --> SF[("Snowflake<br/>RAW")]
  SF --> DBT
  DBT --> MARTS[("Snowflake<br/>STAGING → MARTS")]
  MARTS --> PBI["Power BI"]
  MARTS --> WEB["Streamlit<br/>web dashboard"]
  AF["Airflow DAG<br/>hourly"] -.-> CLIENT
  AF -.-> DBT
  GH["GitHub Actions<br/>daily"] -. "live pull" .-> SF
  GH -.-> DBT
```

## Dashboard

**Web dashboard: <https://nsw-fuel-price-pipeline.streamlit.app/>** (Streamlit on Snowflake, [`dashboard/`](dashboard/README.md);
if it's asleep, give it about 30 seconds to wake)

Power BI on the Snowflake marts ([`powerbi/`](powerbi/README.md)):

![Current prices (live API snapshot, 10 Dec 2026): station map, cheapest stations, average price by brand](powerbi/screenshots/01_current_prices.png)

![Trends: daily average price Aug–Nov 2026, price changes by weekday and brand](powerbi/screenshots/02_trends.png)

## Status

| Layer | Folder | Status |
|---|---|---|
| Batch collection + cleaning (course, team) | `stage1-data-collection/` | Done |
| Real-time MQTT stream + Streamlit dashboard (course, team) | `stage2-realtime-pipeline/` | Done |
| PostgreSQL warehouse + idempotent loader | `warehouse/postgres/`, `docker-compose.yml` | Done, tested |
| dbt models (staging → star schema) + data tests | `dbt/fuel_dbt/` | Done on Postgres: 16 data tests pass on the sample snapshot |
| Snowflake warehouse (raw → staging → marts) | `warehouse/snowflake/` | Done, running on a Snowflake trial (10,432 rows loaded) |
| dbt on Snowflake (`--target snowflake`, adds price-history models) | `dbt/fuel_dbt/` | Done: 39/39 pass with 4 months of price history (537k price changes) |
| Power BI dashboard | `powerbi/` | Done: current-prices and trends pages on Snowflake, via a read-only role + token |
| Airflow orchestration | `orchestration/airflow/`, `docker-compose.yml` | Done locally: Airflow 3.4 in Docker. Hourly API → Postgres → `dbt build`; daily push to Snowflake + `dbt build --target snowflake` (sample file without API keys) |
| Hosted web dashboard (Streamlit on the Snowflake marts) | `dashboard/` | Done: live at <https://nsw-fuel-price-pipeline.streamlit.app/>, via a read-only service user |
| Scheduled cloud refresh (FuelCheck → Snowflake → dbt) | `.github/workflows/refresh.yml` | Built, tested end to end locally; needs the repo secrets (see [`dashboard/`](dashboard/README.md)) |
| CI | `.github/workflows/ci.yml` | Every push: pytest, sample load into a fresh Postgres (idempotency checked), `dbt build`, Snowflake `dbt parse` |
| AWS S3 + Lambda ingestion | `cloud/aws/` | Handler unit-tested, not yet deployed |

## Quick start (local warehouse, no API key needed)

Needs Docker Desktop and Python 3.10+.

```bash
pip install -r requirements.txt
cp .env.example .env                                   # local Postgres settings
docker compose up -d                                   # Postgres 16 + Mosquitto MQTT broker

python warehouse/postgres/load_snapshot.py             # load the repo sample (10,432 rows); re-running is a no-op

cd dbt/fuel_dbt
cp profiles.yml.example profiles.yml
dbt build --profiles-dir .                             # seed + models + tests
```

Then query `marts.fct_current_price`, `marts.dim_station`, `marts.dim_fuel_type` and `marts.dq_summary`.

With FuelCheck credentials in `stage2-realtime-pipeline/.env` you can load a live pull instead:
`python warehouse/postgres/load_snapshot.py --live`.

## The pieces

**Stage 1: batch pipeline** (`stage1-data-collection/`). Authenticates against the FuelCheck API,
retrieves station and price data, merges it with a supplementary petrol-station dataset, cleans it and
stores it for analysis (DuckDB in the course version).

**Stage 2: real-time pipeline** (`stage2-realtime-pipeline/`)
- `src/publisher.py` polls the API, cleans each batch and publishes it to an MQTT topic.
- `src/dashboard.py` subscribes to the topic and renders an auto-refreshing Streamlit map of live prices.
- `sample-data/` holds a real snapshot (late May 2025) so everything can be demoed without an API key.

**Warehouse: PostgreSQL** (`warehouse/postgres/`). The raw landing tables keep every column as text,
so a malformed value never blocks a load. The loader uses `COPY` and records every file or API pull
in `raw.load_log`, so re-runs don't duplicate data.

**Transformation: dbt** (`dbt/fuel_dbt/`)
- `stg_api_prices` types and cleans the data (safe casts, suburb/postcode parsed from the address) and keeps
  the newest price per station and fuel. Bad rows are **labelled** in a `dq_issue` column, not silently dropped.
- Marts: `dim_station`, `dim_fuel_type` (seeded, with an `is_liquid_fuel` flag so EV charging stays out of
  c/L averages), `fct_current_price` (staleness and placeholder-price flags) and `dq_summary`.
- Tests: unique / not-null keys, relationships, accepted values, plus custom tests for grain, price range,
  and "no rows lost" (every staged row is in the fact table or counted as excluded).

**Warehouse: Snowflake + Power BI** (`warehouse/snowflake/`, `powerbi/`). The same raw → staging → marts
design in Snowflake (stage + `COPY INTO`, read-only BI role with token auth), plus the monthly
price-history tables for trend analysis. The dbt project builds the Snowflake staging and marts too
(`dbt build --target snowflake`, key-pair auth). Adapter differences are handled by `adapter.dispatch`
macros. See [`warehouse/README.md`](warehouse/README.md).

**Orchestration and cloud.** An hourly Airflow DAG (extract → load → `dbt build`) replaces the
`while True: sleep(60)` loop; `docker compose --profile airflow up -d` runs it locally at <http://localhost:8080>
(see [`orchestration/airflow/README.md`](orchestration/airflow/README.md)). Work in progress: an AWS SAM template deploys a Lambda that lands raw JSON in a private S3
bucket, with credentials from Secrets Manager.

## What the data shows (sample snapshot)

- 10,432 price rows, 3,093 stations, 37 brands, 10 fuel types. All rows pass the cleaning rules.
- 758 rows are EV charging, almost all priced at 0, so they are excluded from c/L averages.
- About 13% of liquid-fuel prices hadn't been updated for 30+ days (mostly LPG and E85).
- 2 stations report the same price on 3+ fuel types at the same second, flagged as likely placeholders.
- Name + postcode is not unique (95 combinations map to more than one station), so stations are keyed on the API id.

Price history (Aug–Nov 2026, Snowflake):

- 536,973 price changes from 2,455 stations; all pass the cleaning rules. 1,990 history stations match an API
  station on name + postcode, 75 are ambiguous and 397 have no match; the last two are kept as history-only stations.
- Average daily U91 price: 204.3 c/L in August, 241.8 in October, back to 223.4 in November (diesel peaked at 281.5).
- Price changes cluster on weekdays (Thu–Fri about 93k each) and drop off at the weekend (Sunday about 37k).

## Tests

```bash
pytest -q                                   # API client, auth header, Lambda handler, DAG files
cd dbt/fuel_dbt && dbt test --profiles-dir .
```

GitHub Actions runs the same checks on every push, against a throwaway Postgres
([`.github/workflows/ci.yml`](.github/workflows/ci.yml)).

## Security

API credentials are read from `.env` files that are git-ignored (`.env.example` shows the variables). The
cloud template resolves secrets from AWS Secrets Manager at deploy time.

## Team and credits

Course project team (COMP5339, 2025): Adnan Ali, Akarsh Kumar, Akshat Jain, Annie Shorya, Kevin Ninan Mathew.
The 2026 extension (PostgreSQL, dbt, Snowflake, Power BI, Airflow, AWS) is by Annie Shorya.
Stage reports are in `docs/`.
