-- Latest price per station x fuel type (grain: station_id, fuel_code).
with base as (

    select
        *,
        max(last_updated_at) over () as snapshot_as_at   -- roughly when the API was pulled
    from {{ ref('stg_api_prices') }}
    where dq_issue is null

)

select
    station_id,
    fuel_code,
    cast(last_updated_at as date)                                          as price_date,
    last_updated_at,
    price_cents,
    {{ dbt.datediff('last_updated_at', 'snapshot_as_at', 'day') }}         as days_since_update,
    {{ dbt.datediff('last_updated_at', 'snapshot_as_at', 'day') }} > 30    as is_stale,   -- not touched in 30+ days
    is_suspect_placeholder,
    snapshot_as_at,
    source_file
from base
