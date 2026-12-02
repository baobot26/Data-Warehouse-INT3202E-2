WITH filters AS (
    SELECT
        %(date_from)s::date AS date_from,
        %(date_to)s::date AS date_to,
        %(product_category)s::text AS product_category
)
SELECT
    sales.source_order_id,
    COUNT(DISTINCT sales.purchase_date) AS distinct_purchase_dates,
    MIN(sales.purchase_date) AS first_purchase_date,
    MAX(sales.purchase_date) AS last_purchase_date
FROM dw.v_olist_sales_lines sales
CROSS JOIN filters f
WHERE sales.source_order_status = 'delivered'
  AND sales.source_order_id IS NOT NULL
  AND (f.date_from IS NULL OR sales.purchase_date >= f.date_from)
  AND (f.date_to IS NULL OR sales.purchase_date <= f.date_to)
  AND (f.product_category IS NULL OR sales.product_category = f.product_category)
GROUP BY sales.source_order_id
HAVING COUNT(DISTINCT sales.purchase_date) > 1
ORDER BY sales.source_order_id ASC;
