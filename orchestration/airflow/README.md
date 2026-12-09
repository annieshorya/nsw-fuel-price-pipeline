# Orchestration (Airflow)

`dags/fuel_price_pipeline.py` schedules the pipeline hourly:

1. **extract_load**: pulls a snapshot from the FuelCheck API (`ingestion/fuelcheck_client.py`) and
   appends it to `raw.api_price_snapshot` in Postgres (`warehouse/postgres/load_snapshot.py`, idempotent per pull).
   Without API credentials it loads the repo's sample snapshot instead, so the DAG can be demoed without a key
   (after the first run that load is a no-op).
2. **dbt_build**: rebuilds the staging view and marts tables and runs all dbt tests. The run fails if a test fails.

Retries (2, five minutes apart), run history and logs replace the `while True: sleep(60)` loop in
`stage2-realtime-pipeline/src/publisher.py`.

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

For live pulls, add `FUELCHECK_API_KEY` and `FUELCHECK_AUTH_HEADER` to the root `.env` and recreate the container
(`docker compose --profile airflow up -d`).

**Existing Postgres volume:** the `airflow` database is created by `docker/postgres-init/02_airflow_db.sql`, which
only runs when the volume is first created. If your volume predates it, run once:

```bash
docker exec fuel-postgres psql -U fuel -d fuel -c "CREATE DATABASE airflow"
```

Stop with `docker compose --profile airflow down` (add `-v` to also wipe the warehouse data).
