select customer_id, sum(amount) as spent, max(note) as last_note from {{ ref('orders') }} group by customer_id
