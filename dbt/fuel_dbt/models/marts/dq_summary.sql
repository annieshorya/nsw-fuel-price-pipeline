-- Rows that passed vs. were excluded from the marts, by source and reason.
select
    'API snapshot'                  as source,
    coalesce(dq_issue, 'Passed')    as outcome,
    count(*)                        as row_count
from {{ ref('stg_api_prices') }}
group by 1, 2
{% if price_history_enabled() %}
union all

select
    'Price history',
    coalesce(dq_issue, 'Passed'),
    count(*)
from {{ ref('stg_price_history') }}
group by 1, 2
{% endif %}
