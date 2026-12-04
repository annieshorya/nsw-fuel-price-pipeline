-- What each station was charging on each day (Snowflake only).
-- History only records CHANGES, so averaging fct_price_change over-weights stations that
-- change price often. Here each station/fuel gets one row per day, carrying its last known
-- price forward until the next change. Empty until price history is loaded.
-- Port of MARTS.FCT_DAILY_PRICE from warehouse/snowflake/04_marts.sql.
with last_of_day as (   -- if a price changed several times in a day, keep the last one

    select station_id, fuel_code, price_date, price_cents, price_updated_at
    from {{ ref('fct_price_change') }}
    qualify row_number() over (
        partition by station_id, fuel_code, price_date
        order by price_updated_at desc
    ) = 1

),

series as (

    select station_id, fuel_code, min(price_date) as first_date
    from last_of_day
    group by station_id, fuel_code

),

max_day as (

    select max(price_date) as last_date from last_of_day

),

grid as (               -- every station/fuel x every day from its first price to the end of the data

    select s.station_id, s.fuel_code, d.date_day
    from series s
    cross join max_day m
    join {{ ref('dim_date') }} d
        on d.date_day between s.first_date and m.last_date

)

select
    g.station_id,
    g.fuel_code,
    g.date_day                                      as price_date,
    last_value(l.price_cents) ignore nulls over (
        partition by g.station_id, g.fuel_code
        order by g.date_day
        rows between unbounded preceding and current row
    )                                               as price_cents,   -- carried forward
    l.price_cents is not null                       as price_changed_that_day
from grid g
left join last_of_day l
    on  l.station_id = g.station_id
    and l.fuel_code  = g.fuel_code
    and l.price_date = g.date_day
