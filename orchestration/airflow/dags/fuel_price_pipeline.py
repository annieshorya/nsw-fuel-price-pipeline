"""
Airflow DAG: pull a FuelCheck snapshot every hour, land it in PostgreSQL,
then rebuild and test the dbt models.

    extract_load  ->  dbt_build

Replaces the `while True: sleep(60)` polling loop in the course version with a
scheduled, retryable, observable job.

Runs in the `airflow` service of docker-compose.yml (`docker compose --profile
airflow up -d`), which mounts the repo at FUEL_REPO and sets POSTGRES_* for the
warehouse. With FUELCHECK_API_KEY / FUELCHECK_AUTH_HEADER set, each run loads a
live API pull; without them it loads the repo's sample snapshot instead (a no-op
after the first run, since loads are idempotent), so the DAG can be demoed
without API credentials.
"""
from __future__ import annotations

import csv
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from airflow import DAG

try:  # Airflow 3
    from airflow.providers.standard.operators.bash import BashOperator
    from airflow.providers.standard.operators.python import PythonOperator
except ImportError:  # Airflow 2.x
    from airflow.operators.bash import BashOperator
    from airflow.operators.python import PythonOperator

REPO = os.environ.get("FUEL_REPO", "/opt/fuel-pipeline")
DBT_BIN = os.environ.get("DBT_BIN", "dbt")
SAMPLE = Path(REPO) / "stage2-realtime-pipeline" / "sample-data" / "fuelPrice_data.csv"

log = logging.getLogger(__name__)


def _has_api_credentials() -> bool:
    return bool(os.environ.get("FUELCHECK_API_KEY") and os.environ.get("FUELCHECK_AUTH_HEADER"))


def extract_load(**context):
    sys.path.insert(0, REPO)
    from warehouse.postgres.load_snapshot import connect, load_rows

    if _has_api_credentials():
        from ingestion.fuelcheck_client import pull_snapshot

        rows = pull_snapshot()
        if not rows:
            raise ValueError("FuelCheck returned no rows")
        source = f"api_pull_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    else:
        log.warning("No FUELCHECK_* credentials set: loading the repo sample snapshot instead of a live pull")
        with open(SAMPLE, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        source = SAMPLE.name

    with connect() as conn:
        n = load_rows(conn, rows, source)   # 0 = this source was already loaded (idempotent skip)
    return n


# dbt writes target/ and logs/ to /tmp so runs don't churn files in the mounted repo,
# and uses the committed profiles.yml.example (values all come from POSTGRES_* env vars).
DBT_CMD = f"""
set -euo pipefail
mkdir -p /tmp/dbt_profiles
cp {REPO}/dbt/fuel_dbt/profiles.yml.example /tmp/dbt_profiles/profiles.yml
cd {REPO}/dbt/fuel_dbt
{DBT_BIN} build --profiles-dir /tmp/dbt_profiles --target dev \
  --target-path /tmp/dbt_target --log-path /tmp/dbt_logs
"""

with DAG(
    dag_id="fuel_price_pipeline",
    description="FuelCheck API -> PostgreSQL raw -> dbt staging/marts + tests",
    start_date=datetime(2026, 1, 1),
    schedule="@hourly",
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5)},
    tags=["fuel", "dbt", "postgres"],
) as dag:
    load = PythonOperator(task_id="extract_load", python_callable=extract_load)

    dbt_build = BashOperator(task_id="dbt_build", bash_command=DBT_CMD)

    load >> dbt_build
