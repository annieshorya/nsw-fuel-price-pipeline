"""
Small, reusable client for the NSW FuelCheck API (OAuth2 client-credentials).

Used by the Postgres loader, the Airflow DAG and the AWS Lambda function, so the
fetch + flatten logic lives in one place. It produces the same columns as the
original stage-2 publisher (stage2-realtime-pipeline/src/publisher.py).

Credentials come from environment variables (see stage2-realtime-pipeline/.env.example):
    FUELCHECK_API_KEY plus either FUELCHECK_AUTH_HEADER ("Basic <base64>") or
    FUELCHECK_API_SECRET, from which the header is built.
"""
from __future__ import annotations

import base64
import os
import uuid
from datetime import datetime

import requests

TOKEN_URL = "https://api.onegov.nsw.gov.au/oauth/client_credential/accesstoken?grant_type=client_credentials"
PRICES_URL = "https://api.onegov.nsw.gov.au/FuelPriceCheck/v1/fuel/prices"

COLUMNS = [
    "stationid", "brandid", "brand", "code", "name", "address",
    "latitude", "longitude", "isAdBlueAvailable", "fueltype", "price", "lastupdated",
]


def has_credentials(env=os.environ) -> bool:
    """True when enough FUELCHECK_* variables are set to call the API."""
    return bool(env.get("FUELCHECK_API_KEY")
                and (env.get("FUELCHECK_AUTH_HEADER") or env.get("FUELCHECK_API_SECRET")))


def auth_header_from_env(env=os.environ) -> str:
    """FUELCHECK_AUTH_HEADER if set, else "Basic base64(api_key:api_secret)"."""
    if env.get("FUELCHECK_AUTH_HEADER"):
        return env["FUELCHECK_AUTH_HEADER"]
    pair = f"{env['FUELCHECK_API_KEY']}:{env['FUELCHECK_API_SECRET']}".encode()
    return "Basic " + base64.b64encode(pair).decode()


def get_access_token(auth_header: str | None = None, timeout: int = 30) -> str:
    """Exchange the Basic auth header for a bearer token."""
    auth_header = auth_header or auth_header_from_env()
    resp = requests.get(TOKEN_URL, headers={"accept": "application/json", "Authorization": auth_header}, timeout=timeout)
    resp.raise_for_status()
    return resp.json()["access_token"]


def fetch_prices(token: str, api_key: str | None = None, timeout: int = 60) -> dict:
    """Return the raw API payload: {"stations": [...], "prices": [...]}."""
    headers = {
        "accept": "application/json",
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
        "apikey": api_key or os.environ["FUELCHECK_API_KEY"],
        "transactionid": str(uuid.uuid4()),
        "requesttimestamp": datetime.utcnow().strftime("%d/%m/%Y %I:%M:%S %p"),
    }
    resp = requests.get(PRICES_URL, headers=headers, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


def to_records(payload: dict) -> list[dict]:
    """Join each price to its station -> one row per station x fuel type."""
    stations = {s.get("code"): s for s in payload.get("stations", [])}
    rows = []
    for p in payload.get("prices", []):
        st = stations.get(p.get("stationcode"))
        if not st:
            continue
        loc = st.get("location") or {}
        rows.append({
            "stationid": st.get("stationid"),
            "brandid": st.get("brandid"),
            "brand": st.get("brand"),
            "code": st.get("code"),
            "name": st.get("name"),
            "address": st.get("address"),
            "latitude": loc.get("latitude"),
            "longitude": loc.get("longitude"),
            "isAdBlueAvailable": st.get("isAdBlueAvailable"),
            "fueltype": p.get("fueltype"),
            "price": p.get("price"),
            "lastupdated": p.get("lastupdated"),
        })
    return rows


def pull_snapshot() -> list[dict]:
    """Token -> prices -> flat records, in one call."""
    return to_records(fetch_prices(get_access_token()))
