"""
Airflow DAG: once a day, copy the newest snapshot from Postgres to Snowflake and
rebuild the Snowflake marts that Power BI reads.

    push_snapshot  ->  dbt_build_snowflake

Daily rather than hourly to keep Snowflake credit use low (each run wakes the
XSMALL warehouse for a minute or two). Skipped when SNOWFLAKE_* isn't set.
Needs the key-pair file mounted into the container (see docker-compose.yml).
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta

from airflow import DAG

try:  # Airflow 3
    from airflow.providers.standard.operators.bash import BashOperator
except ImportError:  # Airflow 2.x
    from airflow.operators.bash import BashOperator

REPO = os.environ.get("FUEL_REPO", "/opt/fuel-pipeline")
DBT_BIN = os.environ.get("DBT_BIN", "dbt")
DBT_PY = str(os.path.join(os.path.dirname(DBT_BIN), "python")) if os.path.dirname(DBT_BIN) else "python"

# exit code 99 = skip (BashOperator's skip_on_exit_code default).
# A key mounted from Windows shows up as mode 666, which the Snowflake connector rejects
# ("insecure file permissions"), so each task uses a private 600 copy and deletes it on exit.
REQUIRE_SNOWFLAKE = """
if [ -z "${SNOWFLAKE_ACCOUNT:-}" ] || [ ! -r "${SNOWFLAKE_PRIVATE_KEY_PATH:-/nonexistent}" ]; then
  echo "SNOWFLAKE_ACCOUNT or a readable key file is missing: skipping"; exit 99
fi
KEY_COPY="$(mktemp)"
trap 'rm -f "$KEY_COPY"' EXIT
cp "$SNOWFLAKE_PRIVATE_KEY_PATH" "$KEY_COPY" && chmod 600 "$KEY_COPY"
export SNOWFLAKE_PRIVATE_KEY_PATH="$KEY_COPY"
"""

PUSH_CMD = f"""
set -euo pipefail
{REQUIRE_SNOWFLAKE}
{DBT_PY} {REPO}/warehouse/snowflake/push_latest_snapshot.py
"""

DBT_CMD = f"""
set -euo pipefail
{REQUIRE_SNOWFLAKE}
mkdir -p /tmp/dbt_profiles
cp {REPO}/dbt/fuel_dbt/profiles.yml.example /tmp/dbt_profiles/profiles.yml
cd {REPO}/dbt/fuel_dbt
{DBT_BIN} build --profiles-dir /tmp/dbt_profiles --target snowflake \
  --target-path /tmp/dbt_target_sf --log-path /tmp/dbt_logs_sf
"""

with DAG(
    dag_id="fuel_snowflake_daily",
    description="Postgres newest snapshot -> Snowflake RAW -> dbt build --target snowflake",
    start_date=datetime(2026, 1, 1),
    schedule="0 20 * * *",          # 20:00 UTC = 06:00/07:00 Sydney, before anyone opens the dashboard
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=10)},
    tags=["fuel", "dbt", "snowflake"],
) as dag:
    push = BashOperator(task_id="push_snapshot", bash_command=PUSH_CMD)
    dbt_sf = BashOperator(task_id="dbt_build_snowflake", bash_command=DBT_CMD)

    push >> dbt_sf
