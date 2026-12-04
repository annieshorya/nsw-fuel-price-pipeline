-- Monthly price history: one row per price change event (Snowflake only).
-- The history files have no station id, only name / address / postcode.
-- Port of STAGING.STG_PRICE_HISTORY from warehouse/snowflake/03_staging.sql.
with typed as (

    select
        {{ squish(regex_replace_all('service_station_name', '[(]Members Only[)]', '', case_insensitive=true)) }} as station_name,
        upper(service_station_name) like '%(MEMBERS ONLY)%'              as is_members_only,
        {{ squish('address') }}                                          as address,
        initcap(trim(suburb))                                            as suburb,
        to_varchar(try_to_number(trim(postcode)))                        as postcode,
        trim(brand)                                                      as brand,
        upper(trim(fuel_code))                                           as fuel_code,
        price_updated_date                                               as price_updated_raw,   -- kept for debugging
        -- Excel exports dates in several shapes; try the common ones
        {{ safe_timestamp_any('price_updated_date') }}                   as price_updated_at,
        {{ safe_numeric('price') }}                                      as price_cents,
        _source_file                                                     as source_file,
        _loaded_at                                                       as loaded_at
    from {{ source('raw', 'price_history') }}
    where coalesce(service_station_name, fuel_code, price) is not null  -- skip blank rows Excel leaves at the end

),

deduped as (

    -- exact duplicate rows (e.g. the same month loaded twice) are removed across ALL files.
    -- (The course version de-duplicated only the last monthly file.)
    select *
    from typed
    qualify row_number() over (
        partition by station_name, address, postcode, fuel_code, price_updated_raw, price_cents
        order by loaded_at desc
    ) = 1

)

select
    *,
    upper(station_name) || '|' || coalesce(postcode, '????')                 as match_key,
    upper(station_name) || '|' || coalesce(postcode, '????')
                        || '|' || upper(coalesce(address, ''))               as hist_station_key,
    case
        when station_name is null or station_name = ''        then 'missing station name'
        when postcode is null                                 then 'missing or invalid postcode'
        when fuel_code is null                                then 'missing fuel type'
        when price_updated_at is null                         then 'unparseable timestamp'
        when price_cents is null                              then 'unparseable price'
        when fuel_code <> 'EV'
         and price_cents not between 50 and 500               then 'price outside 50-500 c/L'
    end                                                                      as dq_issue
from deduped
