-- Calendar table covering every date in the snapshot and the price history (Snowflake only).
-- Port of MARTS.DIM_DATE from warehouse/snowflake/04_marts.sql.
with bounds as (

    select min(d) as start_date, max(d) as end_date
    from (
        select cast(last_updated_at as date)  as d from {{ ref('stg_api_prices') }}    where dq_issue is null
        union all
        select cast(price_updated_at as date) as d from {{ ref('stg_price_history') }} where dq_issue is null
    )

),

spine as (

    select dateadd('day', row_number() over (order by seq4()) - 1, b.start_date) as date_day
    from table(generator(rowcount => 5000))   -- ~13 years of days
    cross join bounds b

)

select
    date_day,
    year(date_day)                    as year,
    quarter(date_day)                 as quarter,
    month(date_day)                   as month_num,
    monthname(date_day)               as month_name,        -- Jan, Feb, ...
    date_trunc('month', date_day)     as month_start,
    day(date_day)                     as day_of_month,
    dayofweekiso(date_day)            as day_of_week_num,   -- Mon = 1 ... Sun = 7
    dayname(date_day)                 as day_name,          -- Mon, Tue, ...
    dayofweekiso(date_day) in (6, 7)  as is_weekend
from spine
where date_day <= (select end_date from bounds)
