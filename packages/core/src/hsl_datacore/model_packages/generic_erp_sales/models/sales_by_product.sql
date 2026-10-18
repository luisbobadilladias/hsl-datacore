{{ config(materialized='view', schema='serving') }}

select
    order_month,
    product_id,
    product_name,
    product_category,
    product_brand,
    sum(quantity) as quantity,
    sum(amount) as revenue,
    count(distinct order_id) as orders
from {{ ref('fct_sales_lines') }}
group by order_month, product_id, product_name, product_category, product_brand
