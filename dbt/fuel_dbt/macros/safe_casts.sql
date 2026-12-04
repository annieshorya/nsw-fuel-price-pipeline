{#
  Safe casts: return NULL instead of failing on a malformed value.
  Each macro dispatches on the adapter:
    default__   Postgres (no TRY_CAST, so a regex guard decides whether the cast is safe)
    snowflake__ Snowflake TRY_TO_* functions (same as the old hand-run 03_staging.sql)
#}

{% macro safe_double(col) -%}
    {{ return(adapter.dispatch('safe_double', 'fuel_dbt')(col)) }}
{%- endmacro %}

{% macro default__safe_double(col) -%}
    case when trim({{ col }}) ~ '^-?[0-9]+(\.[0-9]+)?$' then trim({{ col }})::double precision end
{%- endmacro %}

{% macro snowflake__safe_double(col) -%}
    try_to_double(trim({{ col }}))
{%- endmacro %}


{% macro safe_numeric(col, precision=7, scale=2) -%}
    {{ return(adapter.dispatch('safe_numeric', 'fuel_dbt')(col, precision, scale)) }}
{%- endmacro %}

{% macro default__safe_numeric(col, precision, scale) -%}
    case when trim({{ col }}) ~ '^-?[0-9]+(\.[0-9]+)?$' then trim({{ col }})::numeric({{ precision }}, {{ scale }}) end
{%- endmacro %}

{% macro snowflake__safe_numeric(col, precision, scale) -%}
    try_to_decimal(trim({{ col }}), {{ precision }}, {{ scale }})
{%- endmacro %}


{# FuelCheck timestamps look like 27/05/2025 06:00:50 #}
{% macro safe_timestamp_dmy(col) -%}
    {{ return(adapter.dispatch('safe_timestamp_dmy', 'fuel_dbt')(col)) }}
{%- endmacro %}

{% macro default__safe_timestamp_dmy(col) -%}
    case when trim({{ col }}) ~ '^[0-9]{2}/[0-9]{2}/[0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2}$'
         then to_timestamp(trim({{ col }}), 'DD/MM/YYYY HH24:MI:SS')::timestamp end
{%- endmacro %}

{% macro snowflake__safe_timestamp_dmy(col) -%}
    try_to_timestamp_ntz(trim({{ col }}), 'DD/MM/YYYY HH24:MI:SS')
{%- endmacro %}


{% macro safe_boolean(col) -%}
    {{ return(adapter.dispatch('safe_boolean', 'fuel_dbt')(col)) }}
{%- endmacro %}

{# Explicit true/false on both adapters, so the two warehouses label the same rows. #}
{% macro default__safe_boolean(col) -%}
    case lower(trim({{ col }})) when 'true' then true when 'false' then false end
{%- endmacro %}


{#
  Price-history timestamps: Excel saves them in several shapes, so try each format in turn.
  Only built on Snowflake for now (Postgres has no raw price_history table).
#}
{% macro safe_timestamp_any(col) -%}
    {{ return(adapter.dispatch('safe_timestamp_any', 'fuel_dbt')(col)) }}
{%- endmacro %}

{# dbt renders every model while parsing, even disabled ones, so only fail at execution time. #}
{% macro default__safe_timestamp_any(col) -%}
    {%- if execute -%}
        {{ exceptions.raise_compiler_error("safe_timestamp_any is only implemented for Snowflake (price history is Snowflake-only).") }}
    {%- endif -%}
    cast(null as timestamp)
{%- endmacro %}

{% macro snowflake__safe_timestamp_any(col) -%}
    coalesce(
        try_to_timestamp_ntz(trim({{ col }}), 'YYYY-MM-DD HH24:MI:SS'),
        try_to_timestamp_ntz(trim({{ col }}), 'YYYY-MM-DD HH24:MI'),
        try_to_timestamp_ntz(trim({{ col }}), 'DD/MM/YYYY HH24:MI:SS'),
        try_to_timestamp_ntz(trim({{ col }}), 'DD/MM/YYYY HH24:MI'),
        try_to_timestamp_ntz(trim({{ col }}), 'DD/MM/YYYY HH12:MI:SS AM'),
        try_to_timestamp_ntz(trim({{ col }}), 'DD/MM/YYYY HH12:MI AM')
    )
{%- endmacro %}
