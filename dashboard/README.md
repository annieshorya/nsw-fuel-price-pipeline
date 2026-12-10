# Hosted dashboard (Streamlit)

**<https://nsw-fuel-price-pipeline.streamlit.app/>**

A public web page of NSW fuel prices, read straight from the Snowflake marts. A scheduled GitHub
Actions job ([`refresh.yml`](../.github/workflows/refresh.yml), about 20:17 UTC daily: FuelCheck → Snowflake → dbt)
refreshes the data, so nothing has to run locally. It needs the repository secrets below. The page shows the snapshot time.

It also depends on the Snowflake trial: when the trial ends, the page can't load data.

- **Find fuel:** search a suburb and distance to get the five cheapest stations with directions, plus nearby suburbs and their cheapest price (tap to narrow). The map is coloured
  blue (cheaper than average) to orange (dearer); click a station for all its prices. The headline cards show the
  cheapest and average price and the saving on a tank.
- **Trends (Aug–Nov 2026):** compare up to four fuels over time, plus price by weekday and when stations change prices.
- **Brands:** each brand's average against all selected stations.
- **Data quality:** rows passed by the dbt cleaning rules, and old prices by fuel.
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
3. **Deploy.** This deployment: <https://nsw-fuel-price-pipeline.streamlit.app/>. Pushes to `master` redeploy it automatically.

## Daily refresh (GitHub Actions)

1. Run [`08_refresh_loader.sql`](../warehouse/snowflake/08_refresh_loader.sql) with the public key of a new key pair.
   It creates `FUEL_LOADER_SVC`, which can only add snapshots to `RAW` and rebuild `STAGING` and `MARTS`.
2. Add four secrets under **Settings → Secrets and variables → Actions**: `FUELCHECK_API_KEY`,
   `FUELCHECK_AUTH_HEADER`, `SNOWFLAKE_ACCOUNT`, and `SNOWFLAKE_PRIVATE_KEY` (the whole `.p8`, BEGIN/END lines included).
3. **Actions → Refresh data → Run workflow** to test it.

A pull with under 5,000 rows fails the run rather than replacing good prices, and an older snapshot never replaces
a newer one. GitHub pauses schedules on public repos after 60 days without activity; re-enable it on the Actions tab.

## Sleep

Free apps go to sleep after a few days without visitors and wake when someone opens the link (about 30 s).
