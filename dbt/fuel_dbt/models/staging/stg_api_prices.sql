-- Typed, cleaned, de-duplicated API snapshot (one row per station x fuel type).
-- Only the most recent load is used: the raw table keeps every pull, but "current price"
-- means the latest snapshot. (Otherwise a station or fuel missing from today's pull, e.g. a
-- closed station, would keep showing its price from an older snapshot.)
-- Bad rows are LABELLED in dq_issue, not dropped; marts keep dq_issue is null.
-- Runs on Postgres and Snowflake: casts and regexes go through macros/ (adapter.dispatch).

-- The raw AdBlue column was named differently in the two landing tables.
{% set adblue_col = 'is_adblue_available' if target.type == 'snowflake' else 'isadblueavailable' %}

with all_loads as (

    select * from {{ source('raw', 'api_price_snapshot') }}

),

latest_load as (

    select _source_file as latest_source_file
    from all_loads
    order by _loaded_at desc
    limit 1

),

source as (

    select a.*
    from all_loads a
    join latest_load l on a._source_file = l.latest_source_file

),

typed as (

    select
        trim(stationid)                                                           as station_id,
        trim(code)                                                                as station_code,
        -- strip "(Members Only)" and collapse repeated spaces
        {{ squish(regex_replace_all('name', '[(]Members Only[)]', '', case_insensitive=true)) }} as station_name,
        upper(name) like '%(MEMBERS ONLY)%'                                       as is_members_only,
        trim(brand)                                                               as brand,
        trim(address)                                                             as address,
        -- "208-212 Pacific Hwy North, Coffs Harbour NSW 2450" -> Coffs Harbour / NSW / 2450
        initcap(trim({{ regex_extract('address', ',[[:space:]]*([^,]*)[[:space:]]+(NSW|ACT)[[:space:]]+[0-9]{4}[[:space:]]*$', 1) }})) as suburb,
        {{ regex_extract('address', '(NSW|ACT)[[:space:]]+[0-9]{4}[[:space:]]*$', 1) }} as state,
        {{ regex_extract('address', '([0-9]{4})[[:space:]]*$', 1) }}              as postcode,
        {{ safe_double('latitude') }}                                             as latitude,
        {{ safe_double('longitude') }}                                            as longitude,
        {{ safe_boolean(adblue_col) }}                                            as has_adblue,
        upper(trim(fueltype))                                                     as fuel_code,
        {{ safe_numeric('price') }}                                               as price_cents,
        {{ safe_timestamp_dmy('lastupdated') }}                                   as last_updated_at,
        _source_file                                                              as source_file,
        _loaded_at                                                                as loaded_at
    from source

),

deduped as (

    -- guard against duplicate station x fuel rows within one snapshot: keep the newest
    select *
    from (
        select
            *,
            row_number() over (
                partition by station_id, fuel_code
                order by last_updated_at desc nulls last, loaded_at desc
            ) as rn
        from typed
    ) ranked
    where rn = 1

)

select
    station_id,
    station_code,
    station_name,
    is_members_only,
    brand,
    address,
    suburb,
    state,
    postcode,
    latitude,
    longitude,
    has_adblue,
    fuel_code,
    price_cents,
    last_updated_at,
    source_file,
    loaded_at,
    -- used to match price-history rows (which have no station id) to API stations
    upper(station_name) || '|' || coalesce(postcode, '????')                  as match_key,
    -- same price on 3+ fuel types at the same second looks like a placeholder, not a real price
    count(*) over (partition by station_id, last_updated_at, price_cents) >= 3 as is_suspect_placeholder,
    case
        when station_id is null                                   then 'missing station id'
        when latitude is null or longitude is null                then 'missing or invalid coordinates'
        when not (latitude between -38 and -28
              and longitude between 140 and 154)                  then 'outside NSW/ACT bounding box'
        when fuel_code is null                                    then 'missing fuel type'
        when price_cents is null                                  then 'unparseable price'
        when last_updated_at is null                              then 'unparseable timestamp'
        when fuel_code <> 'EV' and price_cents not between 50 and 500 then 'price outside 50-500 c/L'
    end                                                           as dq_issue
from deduped
