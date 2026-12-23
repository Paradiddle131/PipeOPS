select order_id, amount * 0.1 as bonus from {{ ref('orders') }}
