{{ config(materialized='view', schema='serving') }}

select
    order_month,
    customer_id,
    customer_name,
    customer_city,
    customer_segment,
    count(distinct order_id) as orders,
    sum(amount) as revenue
from {{ ref('fct_sales_lines') }}
group by order_month, customer_id, customer_name, customer_city, customer_segment
