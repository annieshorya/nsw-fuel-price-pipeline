# Hosted dashboard (Streamlit)

A public web page with live NSW fuel prices, read straight from the Snowflake marts. Airflow pushes a fresh
FuelCheck snapshot to Snowflake daily and dbt rebuilds the marts, so nothing has to run on a laptop for the
page to stay current.

- **Current prices:** map coloured cheapest → dearest, the 25 cheapest stations, average price by brand.
  Filters for fuel, brand, suburb/postcode, and hiding stale prices.
- **Trends (Aug–Nov 2026):** average daily price, the cheapest day of the week, and when stations change prices.
- **Data quality:** rows passed vs excluded by the dbt cleaning rules, and stale prices by fuel.

It connects as `STREAMLIT_READER`, a Snowflake service user with the read-only `BI_READER` role (MARTS only),
using key-pair auth. Query results are cached for an hour, so visitors share them and the XSMALL warehouse
wakes at most a few times an hour.

The course's original real-time dashboard (`stage2-realtime-pipeline/`, MQTT → Streamlit) still runs locally;
it can't be hosted as-is because it needs the MQTT broker on the same machine.

## Run locally

```bash
pip install -r dashboard/requirements.txt
cp dashboard/.streamlit/secrets.toml.example dashboard/.streamlit/secrets.toml   # fill in; git-ignored
cd dashboard && streamlit run streamlit_app.py
```

Locally you can use your own user with `role = "BI_READER"` and `private_key_file = ".../rsa_key.p8"`.

## Deploy on Streamlit Community Cloud (free)

1. **Service user:** run [`../warehouse/snowflake/07_streamlit_reader.sql`](../warehouse/snowflake/07_streamlit_reader.sql)
   in Snowsight with the public key of a new key pair (not your personal one).
2. Sign in at <https://share.streamlit.io> with GitHub, then **Create app → Deploy a public app from GitHub**:
   - Repository: this repo, branch `master`
   - Main file path: `dashboard/streamlit_app.py`
   - **Advanced settings → Python version:** 3.12
   - **Secrets:** paste the block from `.streamlit/secrets.toml.example` with `user = "STREAMLIT_READER"`
     and the full contents of the service user's `.p8` file in `private_key` (keep the BEGIN/END lines).
3. **Deploy.** The app gets a `*.streamlit.app` URL; add it to the main README.

Free apps go to sleep after a few days without visitors and wake when someone opens the link (about 30 s).
