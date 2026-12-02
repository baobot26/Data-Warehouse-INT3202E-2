WITH filters AS (
    SELECT
        %(date_from)s::date AS date_from,
        %(date_to)s::date AS date_to
)
SELECT DISTINCT
    sales.product_category AS product_category
FROM dw.v_olist_sales_lines sales
CROSS JOIN filters f
WHERE sales.source_order_status = 'delivered'
  AND sales.source_order_id IS NOT NULL
  AND NULLIF(BTRIM(sales.product_category), '') IS NOT NULL
  AND (f.date_from IS NULL OR sales.purchase_date >= f.date_from)
  AND (f.date_to IS NULL OR sales.purchase_date <= f.date_to)
ORDER BY product_category ASC;
