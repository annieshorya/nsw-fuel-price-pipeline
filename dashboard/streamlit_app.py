"""
NSW fuel prices: hosted Streamlit dashboard on the Snowflake marts.

Reads FUEL_DB.MARTS as the read-only BI_READER role (key-pair auth). The page itself
needs nothing running locally; a daily GitHub Actions job
(.github/workflows/refresh.yml) loads a FuelCheck snapshot and rebuilds the marts. Query results
are cached for an hour, so visitors share them and the warehouse wakes rarely.

Run locally:   cd dashboard && streamlit run streamlit_app.py
Secrets:       dashboard/.streamlit/secrets.toml (see secrets.toml.example)
"""
from __future__ import annotations

import altair as alt
import numpy as np
import pandas as pd
import pydeck as pdk
import streamlit as st

st.set_page_config(page_title="NSW Fuel Finder", page_icon="⛽", layout="wide")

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
    try:
        return _run(sql)
    except Exception:  # the cached connection may have dropped: reconnect and try once more
        _connection.clear()
        return _run(sql)


def _run(sql: str) -> pd.DataFrame:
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


# --------------------------------------------------------------------------- look and feel
CHEAP, MID, DEAR = "#257de0", "#a3abba", "#f47230"   # blue = cheaper, orange = dearer
INK, INK_SOFT = "#14213d", "#5b6b86"

# One colour per fuel, wherever it appears. B20 is left out of trends (one station).
FUELS = {  # code: (short label, colour)
    "U91": ("Unleaded 91", "#257de0"),
    "E10": ("E10", "#f47230"),
    "P95": ("Premium 95", "#00b894"),
    "P98": ("Premium 98", "#f2a600"),
    "DL": ("Diesel", "#ee7fac"),
    "PDL": ("Premium Diesel", "#008a17"),
    "LPG": ("LPG", "#6a4ce2"),
    "E85": ("E85", "#ec4647"),
    "B20": ("Biodiesel 20", MID),
}
MAX_TREND_FUELS = 4
DAY_FULL = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

CSS = """
<style>
[data-testid="stMainBlockContainer"] {max-width: 1320px; padding-top: 4rem; padding-bottom: 3rem;}
.hero {border-radius: 20px; padding: 1.6rem 1.8rem; margin-bottom: .4rem; border: 1px solid #d3e0f3;
  background: radial-gradient(circle at 88% 15%, rgba(245,184,61,.38), transparent 45%),
              radial-gradient(circle at 10% 110%, rgba(37,125,224,.24), transparent 55%), #eef5fe;}
.hero .h {font-size: clamp(1.7rem, 4vw, 2.6rem); font-weight: 700; line-height: 1.15; color: #14213d;}
.hero .s {color: #44546f; margin-top: .35rem; font-size: 1.02rem;}
.pill {display: inline-flex; align-items: center; gap: .5rem; margin-top: .9rem; padding: .25rem .8rem;
  border-radius: 999px; background: rgba(255,255,255,.8); color: #14213d; font-size: .86rem;}
.dot {width: 8px; height: 8px; border-radius: 50%; background: #f5b83d; animation: pulse 2s infinite;}
@keyframes pulse {0% {box-shadow: 0 0 0 0 rgba(245,184,61,.6);} 70%,100% {box-shadow: 0 0 0 9px rgba(245,184,61,0);}}
.kpis {display: grid; grid-template-columns: repeat(auto-fit, minmax(165px, 1fr)); gap: .9rem; margin: .4rem 0 .8rem;}
.card {background: #ffffff; border: 1px solid #dbe4f0; border-radius: 16px; padding: 1rem 1.15rem;
  transition: transform .18s ease, border-color .18s ease; animation: rise .45s ease both;}
.card, .stn {box-shadow: 0 2px 10px rgba(20,33,61,.06);}
.card:hover {transform: translateY(-3px); border-color: #f5b83d;}
.card .l {color: #5b6b86; font-size: .86rem;}
.card .v {color: #14213d; font-size: 1.9rem; font-weight: 700; line-height: 1.25;}
.card .v small {font-size: .95rem; font-weight: 500; color: #5b6b86;}
.card .d {color: #44546f; font-size: .88rem;}
@keyframes rise {from {opacity: 0; transform: translateY(8px);} to {opacity: 1; transform: none;}}
.stn {display: flex; align-items: center; gap: .85rem; background: #ffffff; border: 1px solid #dbe4f0;
  border-radius: 14px; padding: .65rem .9rem; margin-bottom: .5rem; transition: border-color .18s ease;}
.stn:hover {border-color: #f5b83d;}
.stn .r {flex: none; width: 1.9rem; height: 1.9rem; border-radius: 50%; display: grid; place-items: center;
  background: #e6edf8; color: #44546f; font-weight: 600; font-size: .9rem;}
.stn.first .r {background: #f5b83d; color: #14213d;}
.stn .m {flex: 1; min-width: 0;}
.stn .n {color: #14213d; font-weight: 600; line-height: 1.25;}
.stn .d, .stn .d a {color: #5b6b86; font-size: .83rem;}
.stn .p {flex: none; color: #14213d; font-size: 1.25rem; font-weight: 700; font-variant-numeric: tabular-nums;}
.sel {background: #fff8e6; border: 1px solid #f5b83d; border-radius: 16px; padding: .9rem 1.1rem; margin-bottom: .9rem;}
.sel .n {color: #14213d; font-weight: 700; font-size: 1.05rem;}
.sel .d, .sel .d a {color: #5b6b86; font-size: .85rem;}
.chips {display: flex; flex-wrap: wrap; gap: .4rem; margin-top: .6rem;}
.chip {background: #e6edf8; color: #14213d; border-radius: 999px; padding: .15rem .7rem; font-size: .84rem;}
.legend {display: flex; align-items: center; gap: .6rem; color: #5b6b86; font-size: .84rem; flex-wrap: wrap;}
.legend i {display: inline-block; width: 120px; height: 8px; border-radius: 4px;
  background: linear-gradient(90deg, #257de0, #a3abba, #f47230);}
.legend b {display: inline-block; width: 11px; height: 11px; border-radius: 50%; border: 2px solid #14213d; margin-left: .6rem;}
@media (max-width: 640px) {.kpis {grid-template-columns: 1fr 1fr; gap: .6rem;} .card {padding: .8rem .9rem;} .card .v {font-size: 1.45rem;} .hero {padding: 1.2rem;}}
@media (prefers-reduced-motion: reduce) {.card, .dot {animation: none;} .card, .stn {transition: none;}}
</style>
"""


def html(markup: str) -> None:
    st.markdown(markup, unsafe_allow_html=True)


def esc(value) -> str:
    """Text from the data, safe inside both HTML and Markdown."""
    text = "" if pd.isna(value) else str(value)
    return "".join(f"&#{ord(ch)};" if ch in "&<>\"'*_`~$[]|\\" else ch for ch in text)


def card(label: str, value: str, detail: str) -> str:
    return f'<div class="card"><div class="l">{label}</div><div class="v">{value}</div><div class="d">{detail}</div></div>'


def directions(row) -> str:
    url = f"https://www.google.com/maps/dir/?api=1&destination={row.latitude},{row.longitude}"
    return f'<a href="{url}" target="_blank" rel="noopener">Directions</a>'


def short(code: str) -> str:
    return FUELS.get(code, (code, MID))[0]


# --------------------------------------------------------------------------- calculations
def price_colour(series: pd.Series) -> list[list[int]]:
    """Blue (cheaper) through grey (the average) to orange (dearer), within the current selection."""
    rgb = [[int(h[i:i + 2], 16) for i in (1, 3, 5)] for h in (CHEAP, MID, DEAR)]
    mid = series.mean()
    lo = max(mid - series.quantile(0.05), 0.1)
    hi = max(series.quantile(0.95) - mid, 0.1)
    out = []
    for p in series:
        t = max(min((p - mid) / (hi if p > mid else lo), 1.0), -1.0)
        pole = rgb[2] if t > 0 else rgb[0]
        out.append([int(m + (c - m) * abs(t)) for m, c in zip(rgb[1], pole)] + [215])
    return out


def distance_km(lat, lon, lat0: float, lon0: float):
    """Great-circle distance from every (lat, lon) to one point."""
    la, lo, la0, lo0 = (np.radians(x) for x in (lat, lon, lat0, lon0))
    a = np.sin((la - la0) / 2) ** 2 + np.cos(la) * np.cos(la0) * np.sin((lo - lo0) / 2) ** 2
    return 6371 * 2 * np.arcsin(np.sqrt(a))


def time_ago(ts) -> str:
    minutes = int((pd.Timestamp.now(tz="UTC") - ts).total_seconds() // 60)
    if minutes < 60:
        return f"{max(minutes, 1)} min ago"
    if minutes < 48 * 60:
        n = minutes // 60
        return f"{n} hour{'s' if n != 1 else ''} ago"
    return f"{minutes // 1440} days ago"


MAX_NEARBY = 16


def nearby_suburbs(near: pd.DataFrame, home: str, home_centre) -> pd.DataFrame:
    """The searched suburb, then its nearest neighbours: cheapest price and distance for each."""
    s = (near.dropna(subset=["place"]).groupby("place")
         .agg(price=("price_cents", "min"), lat=("latitude", "median"), lon=("longitude", "median")))
    s["km"] = distance_km(s.lat.astype(float), s.lon.astype(float), *home_centre)
    s.loc[s.index == home, "km"] = 0.0
    return s.sort_values("km").head(MAX_NEARBY)


# --------------------------------------------------------------------------- sections
@st.fragment
def find_fuel(sel: pd.DataFrame, fuel: str, centre, radius: int) -> None:
    ranked = sel.sort_values(["price_cents"] + (["km"] if centre is not None else []))
    left, right = st.columns([3, 2], gap="large")

    with left:
        cols = ["station_id", "station_name", "brand", "suburb", "latitude", "longitude", "price_cents"]
        m = sel.dropna(subset=["latitude", "longitude"])[cols].copy()
        m["colour"] = price_colour(m.price_cents)
        m["price_txt"] = m.price_cents.map("{:.1f}".format)
        top = m[m.station_id.isin(ranked.station_id.head(5))]
        if centre is None:
            view = pdk.ViewState(latitude=-33.3, longitude=149.9, zoom=5.4)
        else:
            view = pdk.ViewState(latitude=centre[0], longitude=centre[1],
                                 zoom={3: 12.2, 5: 11.5, 10: 10.4, 25: 9.1, 50: 8.1}[radius])
        common = dict(get_position="[longitude, latitude]", pickable=True, auto_highlight=True)
        layers = [
            pdk.Layer("ScatterplotLayer", id="stations", data=m, get_fill_color="colour", get_radius=500,
                      radius_min_pixels=4, radius_max_pixels=9, **common),
            pdk.Layer("ScatterplotLayer", id="top", data=top, get_fill_color="colour", stroked=True,
                      get_line_color=[20, 33, 61], line_width_min_pixels=3, get_radius=1200,
                      radius_min_pixels=8, radius_max_pixels=12, **common),
        ]
        picked = st.pydeck_chart(
            pdk.Deck(layers=layers, initial_view_state=view, map_style=None,
                     tooltip={"html": "<b>{station_name}</b><br/>{brand} · {suburb}<br/><b>{price_txt}</b> c/L",
                              "style": {"backgroundColor": "#ffffff", "color": INK, "boxShadow": "0 2px 10px rgba(20,33,61,.2)", "borderRadius": "10px"}}),
            height=540, on_select="rerun", selection_mode="single-object",
            key=f"map_{fuel}_{centre}_{radius}", alt="Map of stations coloured by price",
        )
        html('<div class="legend"><span>Cheaper</span><i></i><span>Dearer than average</span>'
             '<span><b></b> 5 cheapest</span><span>Tap a station for all its prices.</span></div>')

    with right:
        objects = [o for layer in picked.selection.objects.values() for o in layer]
        if objects:
            here = prices[prices.station_id == objects[0]["station_id"]].sort_values("sort_order")
            if not here.empty:
                r = here.iloc[0]
                chips = "".join(f'<span class="chip">{short(x.fuel_code)} <b>{x.price_cents:.1f}</b></span>'
                                for x in here.itertuples())
                html(f'<div class="sel"><div class="n">{esc(r.station_name)}</div>'
                     f'<div class="d">{esc(r.address)} · {directions(r)}</div><div class="chips">{chips}</div></div>')

        st.subheader("Cheapest right now")
        rows = ""
        for i, r in enumerate(ranked.head(5).itertuples(), start=1):
            away = f" · {r.km:.1f} km" if centre is not None else ""
            rows += (f'<div class="stn{" first" if i == 1 else ""}"><div class="r">{i}</div><div class="m">'
                     f'<div class="n">{esc(r.station_name)}</div>'
                     f'<div class="d">{esc(r.suburb)}{away} · {directions(r)}</div></div>'
                     f'<div class="p">{r.price_cents:.1f}</div></div>')
        html(rows)

        with st.expander(f"All {len(ranked):,} stations"):
            show = ["station_name", "suburb", "brand", "price_cents"] + (["km"] if centre is not None else [])
            st.dataframe(
                ranked[show + ["last_updated_at"]], hide_index=True, height=360,
                column_config={
                    "station_name": "Station", "suburb": "Suburb", "brand": "Brand",
                    "price_cents": st.column_config.NumberColumn("c/L", format="%.1f"),
                    "km": st.column_config.NumberColumn("km", format="%.1f"),
                    "last_updated_at": st.column_config.DatetimeColumn("Updated (UTC)", format="D MMM, h:mm a"),
                })


def line_chart(t: pd.DataFrame, codes: list[str]) -> alt.LayerChart:
    """Daily average per fuel with a crosshair that reads out every line."""
    t = t.assign(fuel=t.fuel_code.map(short))
    names = [short(c) for c in codes]
    colour = alt.Color("fuel:N", sort=names, title=None,
                       scale=alt.Scale(domain=names, range=[FUELS[c][1] for c in codes]),
                       legend=alt.Legend(orient="top") if len(codes) > 1 else None)
    x = alt.X("price_date:T", title=None, axis=alt.Axis(format="%d %b", grid=False))
    hover = alt.selection_point(fields=["price_date"], nearest=True, on="pointerover", empty=False, clear="pointerout")
    base = alt.Chart(t)
    lines = base.mark_line(strokeWidth=2.5).encode(
        x=x, y=alt.Y("avg_price:Q", title="cents per litre", scale=alt.Scale(zero=False)), color=colour)
    dots = base.mark_circle(size=75).encode(
        x=x, y="avg_price:Q", color=colour, opacity=alt.condition(hover, alt.value(1), alt.value(0)))
    rule = (base.transform_pivot("fuel", value="avg_price", groupby=["price_date"])
            .mark_rule(color=INK_SOFT).encode(
                x=x, opacity=alt.condition(hover, alt.value(.6), alt.value(0)),
                tooltip=[alt.Tooltip("price_date:T", title="Date", format="%a %d %b %Y")]
                        + [alt.Tooltip(f"{n}:Q", format=".1f") for n in names])
            .add_params(hover))
    return (lines + dots + rule).properties(height=380)


@st.fragment
def trends(fuel: str) -> None:
    trend = daily_trend()
    if trend.empty:
        st.info("No price history loaded yet.")
        return
    trend = trend.assign(price_date=pd.to_datetime(trend.price_date))
    choices = [c for c in FUELS if c != "B20" and c in set(trend.fuel_code)]
    picked = st.pills("Compare fuels", choices, selection_mode="multi", format_func=short,
                      default=[fuel] if fuel in choices else ["U91"], key=f"trend_{fuel}")
    span = st.segmented_control("Period", ["1 month", "2 months", "All"], default="All", key="span") or "All"
    if not picked:
        st.info("Pick at least one fuel to compare.")
        return
    codes = [c for c in choices if c in picked]
    if len(codes) > MAX_TREND_FUELS:
        st.caption(f"Showing the first {MAX_TREND_FUELS} fuels, to keep the lines readable.")
        codes = codes[:MAX_TREND_FUELS]

    last = trend.price_date.max()
    t = trend[trend.fuel_code.isin(codes)]
    if span != "All":
        t = t[t.price_date > last - pd.DateOffset(months=int(span[0]))]

    st.caption("Average cents per litre, and the change over the chosen period")
    tiles = st.columns(MAX_TREND_FUELS)
    for col, code in zip(tiles, codes):
        s = t[t.fuel_code == code].sort_values("price_date").avg_price
        col.metric(f"{short(code)}, {last:%d %b}", f"{s.iloc[-1]:.1f}", f"{s.iloc[-1] - s.iloc[0]:+.1f} in period",
                   delta_color="inverse", border=True)

    st.subheader("Average daily price")
    st.altair_chart(line_chart(t, codes), width="stretch", alt="Average daily fuel price over time")
    st.caption(f"History covers {trend.price_date.min():%d %b} to {last:%d %b %Y}. Each station's last known price is "
               "carried forward to every day, so stations that change price often don't dominate the average.")

    w = week_for(fuel)
    if w.empty:
        return
    left, right = st.columns(2, gap="large")
    x = alt.X("day:N", sort=DAY_NAMES, title=None, axis=alt.Axis(labelAngle=0))
    with left:
        st.subheader(f"{short(fuel)} price by weekday")
        st.altair_chart(
            alt.Chart(w).mark_bar(cornerRadius=4, size=26).encode(
                x=x, y=alt.Y("vs_week:Q", title="c/L vs weekly average"),
                color=alt.condition("datum.vs_week < 0", alt.value(CHEAP), alt.value(DEAR)),
                tooltip=[alt.Tooltip("day:N", title="Day"), alt.Tooltip("vs_week:Q", format="+.2f", title="c/L vs average")],
            ).properties(height=270), width="stretch")
        st.caption("Blue = cheaper than the weekly average, orange = dearer. The differences are small.")
    with right:
        st.subheader("When stations change prices")
        st.altair_chart(
            alt.Chart(w).mark_bar(cornerRadiusEnd=4, size=26, color=CHEAP).encode(
                x=x, y=alt.Y("changes:Q", title="price changes"),
                tooltip=[alt.Tooltip("day:N", title="Day"), alt.Tooltip("changes:Q", format=",", title="Changes"),
                         alt.Tooltip("rises:Q", format=",", title="Rises"), alt.Tooltip("drops:Q", format=",", title="Drops")],
            ).properties(height=270), width="stretch")


def week_for(fuel: str) -> pd.DataFrame:
    w = weekday_pattern()
    w = w[w.fuel_code == fuel].sort_values("dow").copy()
    w["day"] = w.dow.map(lambda d: DAY_NAMES[int(d) - 1])
    w["vs_week"] = w.avg_price - w.avg_price.mean()
    return w


def brands_tab(sel: pd.DataFrame, fuel: str) -> None:
    b = sel.groupby("brand").agg(avg=("price_cents", "mean"), cheapest=("price_cents", "min"),
                                 stations=("station_id", "nunique")).reset_index()
    min_st = 10 if b.stations.max() >= 10 else 1
    b = b[b.stations >= min_st].sort_values("avg")
    b["vs_avg"] = b.avg - sel.price_cents.mean()
    st.subheader(f"{short(fuel)}: brand average vs all stations")
    st.altair_chart(
        alt.Chart(b).mark_bar(cornerRadius=4, size=15).encode(
            x=alt.X("vs_avg:Q", title="c/L below or above the average of the selected stations"),
            y=alt.Y("brand:N", sort=list(b.brand), title=None, axis=alt.Axis(labelLimit=220)),
            color=alt.condition("datum.vs_avg < 0", alt.value(CHEAP), alt.value(DEAR)),
            tooltip=[alt.Tooltip("brand:N", title="Brand"), alt.Tooltip("vs_avg:Q", format="+.1f", title="vs average"),
                     alt.Tooltip("avg:Q", format=".1f", title="Average c/L"), alt.Tooltip("stations:Q", title="Stations")],
        ).properties(height=max(180, 27 * len(b) + 50)), width="stretch")
    if min_st > 1:
        st.caption(f"Brands with at least {min_st} stations in the selection. Location matters too: "
                   "a brand with mostly regional stations can look dearer.")
    with st.expander("See the numbers"):
        st.dataframe(b[["brand", "avg", "cheapest", "stations"]], hide_index=True, column_config={
            "brand": "Brand", "avg": st.column_config.NumberColumn("Average c/L", format="%.1f"),
            "cheapest": st.column_config.NumberColumn("Cheapest c/L", format="%.1f"), "stations": "Stations"})


def quality_tab() -> None:
    dq = data_quality()
    cols = st.columns(3)
    cols[0].metric("Rows checked", f"{dq.row_count.sum():,.0f}", border=True)
    cols[1].metric("Passed the cleaning rules", f"{100 * dq[dq.outcome == 'Passed'].row_count.sum() / dq.row_count.sum():.1f}%",
                   border=True)
    cols[2].metric("Prices over 30 days old", f"{100 * prices.is_stale.mean():.1f}%", border=True)
    stale = prices.groupby("fuel_name").agg(total=("price_cents", "size"), stale=("is_stale", "sum")).reset_index()
    stale["pct"] = 100 * stale.stale.astype(float) / stale.total
    st.subheader("Prices not updated in over 30 days, by fuel")
    st.altair_chart(
        alt.Chart(stale).mark_bar(cornerRadiusEnd=4, size=15, color=CHEAP).encode(
            x=alt.X("pct:Q", title="% of current prices"),
            y=alt.Y("fuel_name:N", sort="-x", title=None, axis=alt.Axis(labelLimit=220)),
            tooltip=[alt.Tooltip("fuel_name:N", title="Fuel"), alt.Tooltip("pct:Q", format=".1f", title="% old"),
                     alt.Tooltip("stale:Q", title="Old prices"), alt.Tooltip("total:Q", title="All prices")],
        ).properties(height=290), width="stretch")
    with st.expander("See the checks by source"):
        st.dataframe(dq, hide_index=True, column_config={
            "source": "Source", "outcome": "Outcome",
            "row_count": st.column_config.NumberColumn("Rows", format="localized")})


# --------------------------------------------------------------------------- page
st.html(CSS)
try:
    prices = current_prices()
except Exception as exc:  # secrets missing / Snowflake unreachable: say so plainly
    st.error("Couldn't load data from Snowflake. Check the app's secrets and that the trial account is active.")
    st.caption(f"{type(exc).__name__}: {str(exc)[:300]}")
    st.stop()

snapshot = pd.to_datetime(prices["snapshot_as_at"].max()).tz_localize("UTC")   # FuelCheck times are UTC
local = snapshot.tz_convert("Australia/Sydney")
html('<div class="hero"><div class="h">⛽ NSW Fuel Finder</div>'
     '<div class="s">Find the cheapest fuel near you, across every FuelCheck station in NSW and the ACT.</div>'
     f'<div class="pill"><span class="dot"></span>Prices from {local:%d %b %Y}, {local:%H:%M} Sydney time '
     f'({time_ago(snapshot)})</div></div>')

# ---- filters
codes = [c for c in FUELS if c in set(prices.fuel_code)]
fuel = st.pills("Fuel", codes, default="U91", format_func=short, key="fuel") or "U91"

places = prices.dropna(subset=["suburb", "postcode", "latitude", "longitude"])
centres = places.groupby(places.suburb + " " + places.postcode.astype(str))[["latitude", "longitude"]].median()
f1, f2, f3 = st.columns([2.2, 2.6, 1.1], vertical_alignment="bottom")
with f1:
    place = st.selectbox("Near", list(centres.index), index=None, placeholder="Suburb or postcode")
with f2:
    radius = st.segmented_control("Within (km)", [3, 5, 10, 25, 50], default=5, format_func=str,
                                  disabled=place is None, key="radius") or 5
with f3:
    with st.popover("Options", icon=":material/tune:", width="stretch"):
        brands = st.multiselect("Brands", sorted(prices[prices.fuel_code == fuel].brand.dropna().unique()),
                                placeholder="All brands")
        tank = st.slider("Litres per fill-up", 20, 120, 50, 5)
        hide_stale = st.toggle("Hide prices over 30 days old", value=True)

sel = prices[(prices.fuel_code == fuel) & ~prices.is_suspect_placeholder.astype(bool)]
if brands:
    sel = sel[sel.brand.isin(brands)]
if hide_stale:
    sel = sel[~sel.is_stale.astype(bool)]
centre, only = None, []
if place:
    centre = (float(centres.loc[place, "latitude"]), float(centres.loc[place, "longitude"]))
    km = distance_km(sel.latitude.astype(float), sel.longitude.astype(float), *centre)
    sel = sel.assign(km=km, place=sel.suburb + " " + sel.postcode.astype(str))[km <= radius]
    suburbs = nearby_suburbs(sel, place, centre)
    if not suburbs.empty:
        only = st.pills(
            f"Nearby suburbs and their cheapest {short(fuel)} (all included; tap to show only some)",
            list(suburbs.index), selection_mode="multi", key=f"nearby_{fuel}_{place}_{radius}",
            format_func=lambda s: f"{s.rsplit(' ', 1)[0]} · {suburbs.price.get(s, 0):.1f}")
        if only:
            sel = sel[sel.place.isin(only)]

if sel.empty:
    st.info(f"No {short(fuel)} prices match. Try a wider distance, another fuel, or fewer brands.")
else:
    # ---- headline numbers
    best, average = sel.loc[sel.price_cents.idxmin()], sel.price_cents.mean()
    saving = (average - best.price_cents) * tank / 100
    cards = [
        card("Cheapest", f"{best.price_cents:.1f} <small>c/L</small>", f"{esc(best.station_name)}, {esc(best.suburb)}"),
        card("Average", f"{average:.1f} <small>c/L</small>",
             f"{len(sel):,} station{'s' if len(sel) != 1 else ''}" + (" in the chosen suburbs" if only else f" within {radius} km" if place else " in NSW and ACT")),
        card(f"Saving on {tank} L", f"&#36;{saving:.2f}", "cheapest vs average station"),
    ]
    week = week_for(fuel)
    if not week.empty:
        low = week.loc[week.vs_week.idxmin()]
        cards.append(card("Usually cheapest on", DAY_FULL[int(low.dow) - 1],
                          f"by {abs(low.vs_week):.1f} c/L, NSW-wide, Aug–Nov 2026"))
    html(f'<div class="kpis">{"".join(cards)}</div>')

    tab_find, tab_trends, tab_brands, tab_dq = st.tabs([
        ":material/map: Find fuel", ":material/trending_up: Trends", ":material/storefront: Brands",
        ":material/verified: Data quality"])
    with tab_find:
        find_fuel(sel, fuel, centre, radius)
    with tab_trends:
        trends(fuel)
    with tab_brands:
        brands_tab(sel, fuel)
    with tab_dq:
        quality_tab()

st.divider()
st.caption(f"Data: NSW Government FuelCheck, refreshed daily through GitHub Actions, Snowflake and dbt. EV charging is "
           f"excluded. Built by Annie Shorya. [Source code]({REPO_URL})")
