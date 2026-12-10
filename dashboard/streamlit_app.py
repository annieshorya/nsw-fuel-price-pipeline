"""
NSW fuel prices: hosted Streamlit dashboard on the Snowflake marts.

Reads FUEL_DB.MARTS as the read-only BI_READER role (key-pair auth). Airflow pushes
a live FuelCheck snapshot to Snowflake daily and dbt rebuilds the marts, so this
page shows current prices without any process running on a laptop. Query results
are cached for an hour, so visitors share them and the warehouse wakes rarely.

Run locally:   cd dashboard && streamlit run streamlit_app.py
Secrets:       dashboard/.streamlit/secrets.toml (see secrets.toml.example)
"""
from __future__ import annotations

import pandas as pd
import altair as alt
import pydeck as pdk
import streamlit as st

st.set_page_config(page_title="NSW Fuel Prices", page_icon="⛽", layout="wide")

REPO_URL = "https://github.com/annieshorya/nsw-fuel-price-pipeline"
CACHE_TTL = 60 * 60
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


# --------------------------------------------------------------------------- data access
def _private_key_der(cfg) -> bytes:
    """Key from secrets: inline PEM (hosted) or a file path (local)."""
    from cryptography.hazmat.primitives import serialization

    if "private_key" in cfg:
        pem = cfg["private_key"].encode()
    else:
        with open(cfg["private_key_file"], "rb") as f:
            pem = f.read()
    password = cfg.get("private_key_passphrase") or None
    key = serialization.load_pem_private_key(pem, password=password.encode() if password else None)
    return key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


@st.cache_resource(show_spinner=False)
def _connection():
    import snowflake.connector

    cfg = st.secrets["snowflake"]
    return snowflake.connector.connect(
        account=cfg["account"],
        user=cfg["user"],
        private_key=_private_key_der(cfg),
        role=cfg.get("role", "BI_READER"),
        warehouse=cfg.get("warehouse", "FUEL_WH"),
        database=cfg.get("database", "FUEL_DB"),
        schema="MARTS",
        client_session_keep_alive=True,
    )


def _query(sql: str) -> pd.DataFrame:
    cur = _connection().cursor()
    try:
        cur.execute(sql)
        cols = [c[0].lower() for c in cur.description]
        df = pd.DataFrame(cur.fetchall(), columns=cols)
    finally:
        cur.close()
    for c in df.columns:  # Snowflake NUMBER arrives as Decimal
        if df[c].dtype == object and len(df) and type(df[c].dropna().iloc[0]).__name__ == "Decimal":
            df[c] = df[c].astype(float)
    return df


@st.cache_data(ttl=CACHE_TTL, show_spinner="Loading current prices…")
def current_prices() -> pd.DataFrame:
    return _query("""
        select f.station_id, s.station_name, s.brand, s.suburb, s.postcode, s.address,
               s.latitude, s.longitude, f.fuel_code, t.fuel_name, t.sort_order,
               f.price_cents, f.last_updated_at, f.days_since_update, f.is_stale,
               f.is_suspect_placeholder, f.snapshot_as_at
        from fct_current_price f
        join dim_station   s on s.station_id = f.station_id
        join dim_fuel_type t on t.fuel_code  = f.fuel_code
        where t.is_liquid_fuel
    """)


@st.cache_data(ttl=CACHE_TTL, show_spinner="Loading price history…")
def daily_trend() -> pd.DataFrame:
    return _query("""
        select fuel_code, price_date, avg(price_cents) as avg_price, count(distinct station_id) as stations
        from fct_daily_price
        group by 1, 2
        order by 1, 2
    """)


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def weekday_pattern() -> pd.DataFrame:
    return _query("""
        with prices as (
            select fuel_code, dayofweekiso(price_date) as dow, avg(price_cents) as avg_price
            from fct_daily_price group by 1, 2
        ),
        changes as (
            select fuel_code, dayofweekiso(price_updated_at) as dow, count(*) as changes,
                   count_if(change_cents > 0) as rises, count_if(change_cents < 0) as drops
            from fct_price_change group by 1, 2
        )
        select p.fuel_code, p.dow, p.avg_price, c.changes, c.rises, c.drops
        from prices p left join changes c using (fuel_code, dow)
    """)


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def data_quality() -> pd.DataFrame:
    return _query("select source, outcome, row_count from dq_summary order by source, row_count desc")


# --------------------------------------------------------------------------- helpers
def price_colour(series: pd.Series) -> list[list[int]]:
    """Green (cheapest) to red (dearest) within the current selection."""
    lo, hi = series.quantile(0.05), series.quantile(0.95)
    span = (hi - lo) or 1.0
    out = []
    for p in series:
        t = min(max((p - lo) / span, 0.0), 1.0)
        out.append([int(40 + 200 * t), int(170 - 120 * t), 70, 200])
    return out


# --------------------------------------------------------------------------- page
try:
    prices = current_prices()
except Exception as exc:  # secrets missing / Snowflake unreachable: say so plainly
    st.error("Couldn't load data from Snowflake. Check the app's secrets and that the trial account is active.")
    st.caption(f"{type(exc).__name__}: {str(exc)[:300]}")
    st.stop()

snapshot = pd.to_datetime(prices["snapshot_as_at"].max())
fuels = (prices[["fuel_code", "fuel_name", "sort_order"]].drop_duplicates()
         .sort_values("sort_order"))
fuel_label = dict(zip(fuels.fuel_code, fuels.fuel_name))

st.title("⛽ NSW fuel prices")
st.caption(
    f"Live FuelCheck data as at **{snapshot:%d %b %Y, %H:%M} UTC**, refreshed daily by an Airflow → Snowflake → dbt "
    f"pipeline. [Source code]({REPO_URL})"
)

with st.sidebar:
    st.header("Filters")
    codes = list(fuels.fuel_code)
    fuel = st.selectbox("Fuel", codes, index=codes.index("U91") if "U91" in codes else 0,
                        format_func=lambda c: f"{fuel_label[c]} ({c})")
    sel = prices[prices.fuel_code == fuel]
    brands = st.multiselect("Brands", sorted(sel.brand.dropna().unique()), placeholder="All brands")
    suburb = st.text_input("Suburb or postcode contains", placeholder="e.g. Parramatta or 2150")
    hide_stale = st.checkbox("Hide prices not updated in 30+ days", value=True)
    st.divider()
    st.caption("Prices in cents per litre. Stale and placeholder-looking prices are flagged by dbt tests "
               "in the pipeline; EV charging is excluded.")

if brands:
    sel = sel[sel.brand.isin(brands)]
if suburb:
    s = suburb.strip().lower()
    sel = sel[sel.suburb.fillna("").str.lower().str.contains(s, regex=False)
              | sel.postcode.fillna("").astype(str).str.contains(s, regex=False)]
if hide_stale:
    sel = sel[~sel.is_stale]
sel = sel[~sel.is_suspect_placeholder]

tab_now, tab_trends, tab_dq = st.tabs(["Current prices", "Trends (Aug–Nov 2026)", "Data quality"])

# ---- current prices
with tab_now:
    if sel.empty:
        st.info("No stations match these filters.")
    else:
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Stations", f"{sel.station_id.nunique():,}")
        k2.metric("Average", f"{sel.price_cents.mean():.1f} c/L")
        k3.metric("Cheapest", f"{sel.price_cents.min():.1f} c/L")
        k4.metric("Dearest", f"{sel.price_cents.max():.1f} c/L")

        left, right = st.columns([3, 2], gap="large")
        with left:
            m = sel.dropna(subset=["latitude", "longitude"]).copy()
            m["colour"] = price_colour(m.price_cents)
            m["price_txt"] = m.price_cents.map(lambda p: f"{p:.1f}")
            view = pdk.ViewState(latitude=m.latitude.mean(), longitude=m.longitude.mean(),
                                 zoom=5.2 if len(m) > 200 else 9, pitch=0)
            layer = pdk.Layer("ScatterplotLayer", data=m, get_position="[longitude, latitude]",
                              get_fill_color="colour", get_radius=1800, radius_min_pixels=3,
                              radius_max_pixels=12, pickable=True)
            st.pydeck_chart(pdk.Deck(layers=[layer], initial_view_state=view, map_style=None,
                                     tooltip={"html": "<b>{station_name}</b><br/>{brand} · {suburb}"
                                                      "<br/>{price_txt} c/L"}),
                            height=520)
            st.caption("Green = cheaper, red = dearer (within the current selection). Hover for details.")
        with right:
            st.subheader("Cheapest stations")
            cheapest = (sel.sort_values("price_cents")
                        [["station_name", "suburb", "brand", "price_cents", "last_updated_at"]]
                        .head(25)
                        .rename(columns={"station_name": "Station", "suburb": "Suburb", "brand": "Brand",
                                         "price_cents": "c/L", "last_updated_at": "Updated"}))
            st.dataframe(cheapest, hide_index=True, height=480,
                         column_config={"c/L": st.column_config.NumberColumn(format="%.1f"),
                                        "Updated": st.column_config.DatetimeColumn(format="D MMM, h:mm a")})

        st.subheader("Average price by brand")
        by_brand = (sel.groupby("brand").agg(avg=("price_cents", "mean"), stations=("station_id", "nunique"))
                    .reset_index())
        min_st = 10 if by_brand.stations.max() >= 10 else 1
        by_brand = by_brand[by_brand.stations >= min_st].sort_values("avg")
        st.altair_chart(
            alt.Chart(by_brand).mark_bar().encode(
                x=alt.X("avg:Q", title="Average c/L", scale=alt.Scale(zero=False)),
                y=alt.Y("brand:N", sort=None, title=None),
                color=alt.Color("avg:Q", scale=alt.Scale(scheme="redyellowgreen", reverse=True), legend=None),
                tooltip=[alt.Tooltip("brand:N"), alt.Tooltip("avg:Q", format=".1f", title="avg c/L"),
                         alt.Tooltip("stations:Q")],
            ).properties(height=max(200, 22 * len(by_brand))),
            width="stretch",
        )
        st.caption(f"Brands with at least {min_st} station(s) in the selection.")

# ---- trends
with tab_trends:
    trend = daily_trend()
    if trend.empty:
        st.info("No price history loaded yet.")
    else:
        t = trend[trend.fuel_code == fuel]
        st.subheader(f"Average daily {fuel_label[fuel]} price")
        st.altair_chart(
            alt.Chart(t).mark_line().encode(
                x=alt.X("price_date:T", title=None),
                y=alt.Y("avg_price:Q", title="c/L", scale=alt.Scale(zero=False)),
                tooltip=[alt.Tooltip("price_date:T", title="Date"),
                         alt.Tooltip("avg_price:Q", format=".1f", title="avg c/L"),
                         alt.Tooltip("stations:Q")],
            ).properties(height=320),
            width="stretch",
        )
        st.caption("Each station's last known price carried forward to every day (fct_daily_price), "
                   "so stations that change price often don't dominate the average.")

        w = weekday_pattern()
        w = w[w.fuel_code == fuel].sort_values("dow").copy()
        if not w.empty:
            w["day"] = w.dow.map(lambda d: DAY_NAMES[int(d) - 1])
            w["vs_week"] = w.avg_price - w.avg_price.mean()
            c1, c2 = st.columns(2, gap="large")
            with c1:
                cheapest_day = w.loc[w.vs_week.idxmin(), "day"]
                st.subheader(f"Cheapest day to fill up: {cheapest_day}")
                st.altair_chart(
                    alt.Chart(w).mark_bar().encode(
                        x=alt.X("day:N", sort=DAY_NAMES, title=None),
                        y=alt.Y("vs_week:Q", title="c/L vs weekly average"),
                        color=alt.condition("datum.vs_week < 0", alt.value("#2e9d5b"), alt.value("#d1495b")),
                        tooltip=[alt.Tooltip("day:N"), alt.Tooltip("vs_week:Q", format="+.2f", title="c/L")],
                    ).properties(height=280),
                    width="stretch",
                )
            with c2:
                st.subheader("When stations change prices")
                st.altair_chart(
                    alt.Chart(w).mark_bar().encode(
                        x=alt.X("day:N", sort=DAY_NAMES, title=None),
                        y=alt.Y("changes:Q", title="price changes"),
                        tooltip=[alt.Tooltip("day:N"), alt.Tooltip("changes:Q", format=","),
                                 alt.Tooltip("rises:Q", format=","), alt.Tooltip("drops:Q", format=",")],
                    ).properties(height=280),
                    width="stretch",
                )

# ---- data quality
with tab_dq:
    st.subheader("Rows passed vs excluded by the cleaning rules")
    st.dataframe(data_quality(), hide_index=True,
                 column_config={"row_count": st.column_config.NumberColumn("rows", format="localized")})
    all_now = prices.copy()
    stale = (all_now.groupby(["fuel_code", "fuel_name"])
             .agg(prices=("price_cents", "size"), stale=("is_stale", "sum")).reset_index())
    stale["stale_pct"] = 100 * stale.stale / stale.prices
    st.subheader("Prices not updated in 30+ days, by fuel")
    st.altair_chart(
        alt.Chart(stale).mark_bar().encode(
            x=alt.X("stale_pct:Q", title="% of current prices"),
            y=alt.Y("fuel_name:N", sort="-x", title=None),
            tooltip=[alt.Tooltip("fuel_name:N", title="fuel"), alt.Tooltip("stale_pct:Q", format=".1f"),
                     alt.Tooltip("stale:Q", title="stale prices"), alt.Tooltip("prices:Q")],
        ).properties(height=260),
        width="stretch",
    )
    st.caption("Stale prices are flagged in dbt (is_stale) and hidden by default in the other tabs.")
