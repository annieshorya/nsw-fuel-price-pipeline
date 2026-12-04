-- Price history, one row per price change event (Snowflake only).
-- Port of MARTS.FCT_PRICE_CHANGE from warehouse/snowflake/04_marts.sql.
select
    m.station_id,
    h.fuel_code,
    cast(h.price_updated_at as date)     as price_date,
    h.price_updated_at,
    h.price_cents,
    -- how much the price moved vs. that station's previous price for the same fuel
    h.price_cents - lag(h.price_cents) over (
        partition by m.station_id, h.fuel_code
        order by h.price_updated_at
    )                                    as change_cents,
    h.source_file
from {{ ref('stg_price_history') }} h
join {{ ref('stg_history_station_map') }} m
    on m.hist_station_key = h.hist_station_key
where h.dq_issue is null
