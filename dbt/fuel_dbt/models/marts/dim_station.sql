-- One row per station, keyed on the API station id
-- (name + postcode is NOT unique: several "7-Eleven Blacktown" stations share 2148).
-- On Snowflake, price-history stations that can't be matched to exactly one API station
-- are added with an "H-" id and no coordinates (see stg_history_station_map), so their
-- prices are not lost.
with api as (

    select *
    from (
        select
            *,
            row_number() over (partition by station_id order by last_updated_at desc) as rn
        from {{ ref('stg_api_prices') }}
        where dq_issue is null
    ) latest
    where rn = 1

){% if price_history_enabled() %},

matched as (   -- API stations that also appear in the price history

    select distinct station_id
    from {{ ref('stg_history_station_map') }}
    where match_status = 'matched to API station'

),

hist_only as (

    select *
    from (
        select
            m.station_id, h.station_name, h.brand, h.address, h.suburb, h.postcode,
            h.is_members_only, m.match_status,
            row_number() over (partition by m.station_id order by h.price_updated_at desc) as rn
        from {{ ref('stg_price_history') }} h
        join {{ ref('stg_history_station_map') }} m
            on m.hist_station_key = h.hist_station_key
        where h.dq_issue is null
          and m.match_status <> 'matched to API station'
    ) latest
    where rn = 1

){% endif %}

select
    a.station_id,
    a.station_code,
    a.station_name,
    a.brand,
    a.address,
    a.suburb,
    a.state,
    a.postcode,
    a.latitude,
    a.longitude,
    a.has_adblue,
    a.is_members_only,
    true                                                   as in_api_snapshot,
    {% if price_history_enabled() -%}
    mt.station_id is not null                              as in_price_history,
    {%- else -%}
    false                                                  as in_price_history,
    {%- endif %}
    'API'                                                  as station_source
from api a
{% if price_history_enabled() -%}
left join matched mt
    on mt.station_id = a.station_id

union all

select
    station_id,
    cast(null as {{ dbt.type_string() }}),                 -- station_code
    station_name,
    brand,
    address,
    suburb,
    cast(null as {{ dbt.type_string() }}),                 -- state
    postcode,
    cast(null as {{ dbt.type_float() }}),                  -- latitude
    cast(null as {{ dbt.type_float() }}),                  -- longitude
    cast(null as {{ dbt.type_boolean() }}),                -- has_adblue
    is_members_only,
    false,
    true,
    'History only: ' || match_status
from hist_only
{%- endif %}
