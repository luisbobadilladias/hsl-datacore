{{ config(materialized='view', schema='serving') }}

with monthly as (
    select
        order_month,
        count(distinct order_id) as orders,
        count(distinct customer_id) as customers,
        sum(amount) as revenue
    from {{ ref('fct_sales_lines') }}
    group by order_month
)

select
    this_month.order_month,
    this_month.orders,
    this_month.customers,
    this_month.revenue,
    this_month.revenue / nullif(this_month.orders, 0) as avg_ticket,
    prev_month.revenue as revenue_prev_month,
    (this_month.revenue - prev_month.revenue) / nullif(prev_month.revenue, 0) as revenue_growth_mom
from monthly as this_month
left join monthly as prev_month
    on prev_month.order_month = cast({{ dbt.dateadd('month', -1, 'this_month.order_month') }} as date)
