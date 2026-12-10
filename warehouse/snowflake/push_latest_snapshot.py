"""
Load an API snapshot into Snowflake RAW.API_PRICE_SNAPSHOT, so the Snowflake marts
(Power BI, the web dashboard) see current prices. Follow with `dbt build --target snowflake`.

    python warehouse/snowflake/push_latest_snapshot.py          # newest snapshot in Postgres (Airflow DAG)
    python warehouse/snowflake/push_latest_snapshot.py --live   # pull from FuelCheck now, no Postgres
                                                                # (.github/workflows/refresh.yml)

The marts only use the newest load, so two guards protect them:
  - a live pull with fewer than MIN_LIVE_ROWS rows is an error, not a load;
  - a snapshot that is not newer than the newest API pull in Snowflake is skipped
    (this also makes re-runs a no-op).

Env: POSTGRES_* (without --live), FUELCHECK_* (with --live) and SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER,
SNOWFLAKE_PRIVATE_KEY_PATH [, SNOWFLAKE_PRIVATE_KEY_PASSPHRASE, SNOWFLAKE_ROLE,
SNOWFLAKE_WAREHOUSE, SNOWFLAKE_DATABASE].
"""
import argparse
import csv
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from ingestion.fuelcheck_client import COLUMNS, pull_snapshot  # noqa: E402

RAW_COLS = [c.lower() for c in COLUMNS]
MIN_LIVE_ROWS = 5_000   # a normal pull is about 10,600 rows


def live_snapshot(pull=pull_snapshot):
    """(source name, rows) from the FuelCheck API; raises if the pull looks incomplete."""
    records = pull()
    if len(records) < MIN_LIVE_ROWS:
        raise RuntimeError(f"live pull returned only {len(records):,} rows (expected {MIN_LIVE_ROWS:,}+): not loading")
    source = f"api_pull_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    return source, [[r[c] for c in COLUMNS] for r in records]


def is_newer(stem, newest_in_snowflake):
    """Should this snapshot be loaded, given the newest api_pull_<UTC time> already in Snowflake?"""
    if newest_in_snowflake is None:
        return True
    return stem.startswith("api_pull_") and stem > newest_in_snowflake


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
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="pull from the FuelCheck API instead of reading Postgres")
    args = ap.parse_args()

    if args.live:
        source, rows = live_snapshot()
    else:
        from warehouse.postgres.load_snapshot import connect as pg_connect
        with pg_connect() as pg:
            source, rows = latest_snapshot(pg)
    if not rows:
        print("no snapshot in Postgres yet: nothing to push")
        return

    stem = re.sub(r"[^A-Za-z0-9_]", "_", Path(source).stem)   # e.g. api_pull_20261210T020000Z
    sf = sf_connect()
    try:
        cur = sf.cursor()
        newest = cur.execute(
            "SELECT MAX(REGEXP_SUBSTR(_SOURCE_FILE, 'api_pull_[0-9]{8}T[0-9]{6}Z')) FROM RAW.API_PRICE_SNAPSHOT"
        ).fetchone()[0]
        if not is_newer(stem, newest):
            print(f"skip: {source} is not newer than {newest}, already in Snowflake")
            return

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / f"{stem}.csv"
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(COLUMNS)
                w.writerows(rows)
            cur.execute(f"PUT 'file://{path.as_posix()}' @RAW.LANDING/api_pulls AUTO_COMPRESS=TRUE OVERWRITE=TRUE")

        result = cur.execute(f"""
            COPY INTO RAW.API_PRICE_SNAPSHOT
            FROM (SELECT $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12,
                         METADATA$FILENAME, CURRENT_TIMESTAMP()
                  FROM @RAW.LANDING/api_pulls)
            PATTERN = '.*{stem}[.]csv([.]gz)?'
            ON_ERROR = 'ABORT_STATEMENT'""").fetchall()
        loaded = sum(r[3] for r in result if len(r) > 3 and isinstance(r[3], int))
        if loaded != len(rows):
            raise RuntimeError(f"COPY loaded {loaded:,} of {len(rows):,} rows from {source}")
        print(f"pushed {source}: {loaded:,} rows into RAW.API_PRICE_SNAPSHOT")
    finally:
        sf.close()


if __name__ == "__main__":
    main()
