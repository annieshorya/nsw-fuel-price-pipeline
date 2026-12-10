"""Unit tests for the shared FuelCheck client and the Lambda handler (run from repo root: pytest -q)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "cloud" / "aws" / "lambda_ingest"))

from ingestion.fuelcheck_client import COLUMNS, auth_header_from_env, has_credentials, to_records  # noqa: E402

PAYLOAD = {
    "stations": [
        {"stationid": "1-ABC", "brandid": "B1", "brand": "Shell", "code": 42, "name": "Shell Newtown",
         "address": "1 King St, Newtown NSW 2042", "location": {"latitude": -33.9, "longitude": 151.18},
         "isAdBlueAvailable": False},
    ],
    "prices": [
        {"stationcode": 42, "fueltype": "U91", "price": 189.9, "lastupdated": "25/09/2026 07:15:00"},
        {"stationcode": 42, "fueltype": "E10", "price": 187.9, "lastupdated": "25/09/2026 07:15:00"},
        {"stationcode": 999, "fueltype": "DL", "price": 199.9, "lastupdated": "25/09/2026 07:15:00"},  # unknown station
    ],
}


def test_to_records_joins_prices_to_stations():
    rows = to_records(PAYLOAD)
    assert len(rows) == 2                       # the price for an unknown station is dropped
    assert list(rows[0].keys()) == COLUMNS      # same columns as the publisher / raw table
    assert rows[0]["latitude"] == -33.9 and rows[0]["fueltype"] == "U91"


def test_auth_header_built_from_key_and_secret():
    env = {"FUELCHECK_API_KEY": "key", "FUELCHECK_API_SECRET": "secret"}
    assert auth_header_from_env(env) == "Basic a2V5OnNlY3JldA=="          # base64("key:secret")
    assert auth_header_from_env({**env, "FUELCHECK_AUTH_HEADER": "Basic x"}) == "Basic x"


def test_has_credentials():
    assert not has_credentials({})
    assert not has_credentials({"FUELCHECK_API_KEY": "key"})
    assert has_credentials({"FUELCHECK_API_KEY": "key", "FUELCHECK_API_SECRET": "secret"})
    assert has_credentials({"FUELCHECK_API_KEY": "key", "FUELCHECK_AUTH_HEADER": "Basic x"})


def test_airflow_dag_files_are_valid_python():
    import ast

    dags = sorted((ROOT / "orchestration" / "airflow" / "dags").glob("*.py"))
    assert dags
    for path in dags:
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_live_snapshot_rejects_a_short_pull(monkeypatch):
    import pytest
    from warehouse.snowflake import push_latest_snapshot as push

    rows = to_records(PAYLOAD)
    with pytest.raises(RuntimeError, match="only 2 rows"):
        push.live_snapshot(pull=lambda: rows)
    monkeypatch.setattr(push, "MIN_LIVE_ROWS", 2)
    source, loaded = push.live_snapshot(pull=lambda: rows)
    assert source.startswith("api_pull_") and len(loaded) == 2
    assert loaded[0][COLUMNS.index("fueltype")] == "U91"


def test_only_newer_snapshots_are_loaded():
    from warehouse.snowflake.push_latest_snapshot import is_newer

    newest = "api_pull_20261210T022712Z"
    assert is_newer("fuelPrice_data", None)                  # empty warehouse: anything goes
    assert is_newer("api_pull_20261211T201700Z", newest)
    assert not is_newer(newest, newest)                      # already loaded
    assert not is_newer("api_pull_20261209T000000Z", newest)
    assert not is_newer("fuelPrice_data", newest)            # the sample never replaces live data


class FakeS3:
    def __init__(self):
        self.calls = []

    def put_object(self, **kwargs):
        self.calls.append(kwargs)


def test_lambda_writes_partitioned_json(monkeypatch):
    from handler import lambda_handler

    monkeypatch.setenv("RAW_BUCKET", "test-bucket")
    s3 = FakeS3()
    out = lambda_handler({}, None, s3_client=s3, pull=lambda: to_records(PAYLOAD))

    assert out["row_count"] == 2
    call = s3.calls[0]
    assert call["Bucket"] == "test-bucket"
    assert call["Key"].startswith("raw/fuelcheck/dt=") and call["Key"].endswith(".json")
    assert json.loads(call["Body"])["row_count"] == 2
