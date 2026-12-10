"""
Copy the newest API snapshot from Postgres (raw.api_price_snapshot) into Snowflake
RAW.API_PRICE_SNAPSHOT, so the Snowflake marts (and Power BI) see live prices.

    python warehouse/snowflake/push_latest_snapshot.py

Idempotent: if that snapshot is already in Snowflake it does nothing. Used by the
daily Airflow DAG `fuel_snowflake_daily`, followed by `dbt build --target snowflake`.

Env: POSTGRES_* (as for the Postgres loader) and SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER,
SNOWFLAKE_PRIVATE_KEY_PATH [, SNOWFLAKE_PRIVATE_KEY_PASSPHRASE, SNOWFLAKE_ROLE,
SNOWFLAKE_WAREHOUSE, SNOWFLAKE_DATABASE].
"""
import csv
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ingestion.fuelcheck_client import COLUMNS  # noqa: E402
from warehouse.postgres.load_snapshot import connect as pg_connect  # noqa: E402

RAW_COLS = [c.lower() for c in COLUMNS]


def latest_snapshot(pg):
    with pg.cursor() as cur:
        cur.execute("SELECT source_file FROM raw.load_log ORDER BY loaded_at DESC LIMIT 1")
        row = cur.fetchone()
        if not row:
            return None, []
        source = row[0]
        cur.execute(f"SELECT {', '.join(RAW_COLS)} FROM raw.api_price_snapshot WHERE _source_file = %s", (source,))
        return source, cur.fetchall()


def sf_connect():
    import snowflake.connector

    kwargs = dict(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.environ["SNOWFLAKE_USER"],
        private_key_file=os.environ["SNOWFLAKE_PRIVATE_KEY_PATH"],
        role=os.environ.get("SNOWFLAKE_ROLE", "SYSADMIN"),
        warehouse=os.environ.get("SNOWFLAKE_WAREHOUSE", "FUEL_WH"),
        database=os.environ.get("SNOWFLAKE_DATABASE", "FUEL_DB"),
        schema="RAW",
    )
    if os.environ.get("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE"):
        kwargs["private_key_file_pwd"] = os.environ["SNOWFLAKE_PRIVATE_KEY_PASSPHRASE"]
    return snowflake.connector.connect(**kwargs)


def main():
    with pg_connect() as pg:
        source, rows = latest_snapshot(pg)
    if not rows:
        print("no snapshot in Postgres yet: nothing to push")
        return

    stem = re.sub(r"[^A-Za-z0-9_]", "_", Path(source).stem)   # e.g. api_pull_20261210T020000Z
    sf = sf_connect()
    try:
        cur = sf.cursor()
        already = cur.execute(
            "SELECT COUNT(*) FROM RAW.API_PRICE_SNAPSHOT WHERE _SOURCE_FILE ILIKE %s", (f"%{stem}%",)
        ).fetchone()[0]
        if already:
            print(f"skip: {source} already in Snowflake ({already:,} rows)")
            return

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"{stem}.csv"
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(COLUMNS)
                w.writerows(rows)
            cur.execute(f"PUT 'file://{path.as_posix()}' @RAW.LANDING/airflow AUTO_COMPRESS=TRUE OVERWRITE=TRUE")

        result = cur.execute(f"""
            COPY INTO RAW.API_PRICE_SNAPSHOT
            FROM (SELECT $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12,
                         METADATA$FILENAME, CURRENT_TIMESTAMP()
                  FROM @RAW.LANDING/airflow)
            PATTERN = '.*{stem}[.]csv([.]gz)?'
            ON_ERROR = 'ABORT_STATEMENT'""").fetchall()
        loaded = sum(r[3] for r in result if len(r) > 3 and isinstance(r[3], int))
        print(f"pushed {source}: {loaded:,} rows into RAW.API_PRICE_SNAPSHOT")
    finally:
        sf.close()


if __name__ == "__main__":
    main()
