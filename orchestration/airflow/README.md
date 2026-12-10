# Orchestration (Airflow)

`dags/fuel_price_pipeline.py` schedules the pipeline hourly:

1. **extract_load**: pulls a snapshot from the FuelCheck API (`ingestion/fuelcheck_client.py`) and
   appends it to `raw.api_price_snapshot` in Postgres (`warehouse/postgres/load_snapshot.py`, idempotent per pull).
   Without API credentials it loads the repo's sample snapshot instead, so the DAG can be demoed without a key
   (after the first run that load is a no-op).
2. **dbt_build**: rebuilds the staging view and marts tables and runs all dbt tests. The run fails if a test fails.

Retries (2, five minutes apart), run history and logs replace the `while True: sleep(60)` loop in
`stage2-realtime-pipeline/src/publisher.py`.

`dags/fuel_snowflake_daily.py` runs once a day (20:00 UTC, early morning in Sydney) so the dashboard sees live data:

1. **push_snapshot**: copies the newest snapshot from Postgres into Snowflake `RAW.API_PRICE_SNAPSHOT`
   (`warehouse/snowflake/push_latest_snapshot.py`; does nothing if Snowflake already has that snapshot or a newer one).
2. **dbt_build_snowflake**: `dbt build --target snowflake`, so the marts Power BI reads are rebuilt and tested.

The hosted dashboard is refreshed by GitHub Actions instead (`.github/workflows/refresh.yml`); this DAG is the local
equivalent. Running both is safe, as an older snapshot never replaces a newer one, but it is extra Snowflake use.

Daily rather than hourly keeps Snowflake credit use low. Both tasks are **skipped** (not failed) when
`SNOWFLAKE_ACCOUNT` or the key file is missing.

## Run it locally

Airflow 3.4 runs as one container (`airflow standalone`: api-server, scheduler, dag-processor and triggerer,
LocalExecutor) next to the warehouse Postgres, which also holds Airflow's metadata in a separate `airflow` database.
dbt lives in its own virtualenv inside the image (`Dockerfile`) so its pins can't clash with Airflow's.

```bash
docker compose --profile airflow up -d --build      # first build takes a few minutes
```

Open <http://localhost:8080>. This is a **local dev setup only**: there is no login and every visitor is an admin
(`SIMPLE_AUTH_MANAGER_ALL_ADMINS`). The DAG starts paused; unpause it to run hourly, or trigger it by hand:

```bash
docker exec fuel-airflow airflow dags unpause fuel_price_pipeline
docker exec fuel-airflow airflow dags trigger fuel_price_pipeline
```

### Live data

1. **FuelCheck API key:** register at <https://api.nsw.gov.au/>, create an app, and subscribe it to the
   **Fuel API** (free). Put the app's key and secret in the root `.env`:
   ```
   FUELCHECK_API_KEY=...
   FUELCHECK_API_SECRET=...
   ```
2. **Snowflake** (for the daily push): set `SNOWFLAKE_ACCOUNT` and `SNOWFLAKE_USER` in your shell or `.env` (the
   same values dbt uses), and keep the key at `~/.snowflake/rsa_key.p8`, or set `SNOWFLAKE_KEY_DIR` to its folder.
   The folder is mounted read-only into the container.
3. Recreate the container so it picks up the new settings, and switch both DAGs on:
   ```bash
   docker compose --profile airflow up -d
   docker exec fuel-airflow airflow dags unpause fuel_price_pipeline
   docker exec fuel-airflow airflow dags unpause fuel_snowflake_daily
   ```

After the next hourly run, Postgres has a live pull; after the next daily run, so does Snowflake. Then refresh
Power BI. Page 1 shows the newest price per station, so it moves from the May 2025 sample to today's prices.

**Existing Postgres volume:** the `airflow` database is created by `docker/postgres-init/02_airflow_db.sql`, which
only runs when the volume is first created. If your volume predates it, run once:

```bash
docker exec fuel-postgres psql -U fuel -d fuel -c "CREATE DATABASE airflow"
```

Stop with `docker compose --profile airflow down` (add `-v` to also wipe the warehouse data).
