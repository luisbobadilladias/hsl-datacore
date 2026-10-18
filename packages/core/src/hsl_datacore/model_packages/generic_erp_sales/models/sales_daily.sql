{{ config(materialized='view', schema='serving') }}

select
    order_date,
    count(distinct order_id) as orders,
    count(*) as lines,
    count(distinct customer_id) as customers,
    sum(quantity) as quantity,
    sum(amount) as revenue
from {{ ref('fct_sales_lines') }}
group by order_date
