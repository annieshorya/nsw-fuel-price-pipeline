{#
  Cross-warehouse regex helpers.
  Write patterns WITHOUT backslashes (use [[:space:]], [0-9], [(] ...): Postgres and Snowflake
  treat backslashes in string literals differently, POSIX bracket classes work the same in both.
#}

{# Return capture group `group` of the first match, or NULL. #}
{% macro regex_extract(expr, pattern, group=1) -%}
    {{ return(adapter.dispatch('regex_extract', 'fuel_dbt')(expr, pattern, group)) }}
{%- endmacro %}

{% macro default__regex_extract(expr, pattern, group) -%}
    (regexp_match({{ expr }}, '{{ pattern }}'))[{{ group }}]
{%- endmacro %}

{% macro snowflake__regex_extract(expr, pattern, group) -%}
    regexp_substr({{ expr }}, '{{ pattern }}', 1, 1, 'e', {{ group }})
{%- endmacro %}


{# Replace every match. #}
{% macro regex_replace_all(expr, pattern, replacement, case_insensitive=false) -%}
    {{ return(adapter.dispatch('regex_replace_all', 'fuel_dbt')(expr, pattern, replacement, case_insensitive)) }}
{%- endmacro %}

{% macro default__regex_replace_all(expr, pattern, replacement, case_insensitive) -%}
    regexp_replace({{ expr }}, '{{ pattern }}', '{{ replacement }}', '{{ "gi" if case_insensitive else "g" }}')
{%- endmacro %}

{% macro snowflake__regex_replace_all(expr, pattern, replacement, case_insensitive) -%}
    regexp_replace({{ expr }}, '{{ pattern }}', '{{ replacement }}', 1, 0, '{{ "i" if case_insensitive else "c" }}')
{%- endmacro %}


{# Collapse runs of whitespace to one space and trim. #}
{% macro squish(expr) -%}
    trim({{ regex_replace_all(expr, '[[:space:]]+', ' ') }})
{%- endmacro %}
