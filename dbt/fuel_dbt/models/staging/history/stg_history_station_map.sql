-- Which API station does each history station belong to? (Snowflake only)
-- Match on name + postcode, but ONLY when exactly one API station has that name + postcode.
-- Ambiguous or unmatched history stations get their own id ("H-...") so their prices
-- are still kept, just without map coordinates.
-- Port of STAGING.STG_HISTORY_STATION_MAP from warehouse/snowflake/03_staging.sql.
with api_keys as (

    select
        match_key,
        min(station_id)            as api_station_id,
        count(distinct station_id) as n_api_stations
    from {{ ref('stg_api_prices') }}
    where dq_issue is null
    group by match_key

),

hist_stations as (

    select distinct hist_station_key, match_key
    from {{ ref('stg_price_history') }}
    where dq_issue is null

)

select
    h.hist_station_key,
    case when a.n_api_stations = 1 then a.api_station_id
         else 'H-' || left(md5(h.hist_station_key), 12)
    end                                                                  as station_id,
    case when a.n_api_stations = 1 then 'matched to API station'
         when a.n_api_stations > 1 then 'ambiguous (several API stations share name + postcode)'
         else 'no API match'
    end                                                                  as match_status
from hist_stations h
left join api_keys a
    on a.match_key = h.match_key
