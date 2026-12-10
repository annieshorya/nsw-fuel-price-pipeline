# Airflow image for the fuel pipeline: Airflow 3 + the loader's dependencies,
# with dbt in its own virtualenv so its pins can't clash with Airflow's.
FROM apache/airflow:3.4.0

RUN pip install --no-cache-dir "psycopg2-binary>=2.9" "requests>=2.31" "python-dotenv>=1.0"

RUN python -m venv /home/airflow/dbt-venv \
 && /home/airflow/dbt-venv/bin/pip install --no-cache-dir "dbt-core>=1.10" "dbt-postgres>=1.9" "dbt-snowflake>=1.10"
