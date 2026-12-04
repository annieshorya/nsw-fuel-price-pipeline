{#
  The monthly price-history models (models/*/history/) need the RAW.PRICE_HISTORY table,
  which only the Snowflake layer has (warehouse/snowflake/02_load_raw.sql).
  Keep this in step with the +enabled lines for the history folders in dbt_project.yml
  (dbt_project.yml can't call project macros, so the condition is written there too).
#}
{% macro price_history_enabled() -%}
    {{ return(target.type == 'snowflake') }}
{%- endmacro %}
