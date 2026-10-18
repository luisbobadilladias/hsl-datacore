{{ config(materialized='table') }}

with lines as (
    select * from {{ ref('generic_erp_sales__sales_lines') }}
    where coalesce(is_cancelled, false) = false
),

customers as (
    select * from {{ ref('generic_erp_sales__customers') }}
),

products as (
    select * from {{ ref('generic_erp_sales__products') }}
)

select
    lines.order_id,
    lines.line_id,
    lines.order_date,
    cast({{ dbt.date_trunc('month', 'lines.order_date') }} as date) as order_month,
    lines.customer_id,
    customers.customer_name,
    customers.city as customer_city,
    customers.segment as customer_segment,
    lines.product_id,
    products.product_name,
    products.category as product_category,
    products.brand as product_brand,
    lines.quantity,
    lines.unit_price,
    lines.amount,
    lines.currency
from lines
left join customers on customers.customer_id = lines.customer_id
left join products on products.product_id = lines.product_id
