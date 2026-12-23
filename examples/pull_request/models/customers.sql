select customer_id, count(order_id) as orders from {{ ref('orders') }} group by customer_id
