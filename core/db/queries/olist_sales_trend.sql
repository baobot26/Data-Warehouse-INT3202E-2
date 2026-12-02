WITH filters AS (
    SELECT
        %(date_from)s::date AS date_from,
        %(date_to)s::date AS date_to,
        %(product_category)s::text AS product_category
), daily AS (
    SELECT
        sales.purchase_date,
        COUNT(DISTINCT sales.source_order_id) AS order_count,
        COALESCE(SUM(sales.quantity), 0) AS units_sold,
        COALESCE(SUM(sales.merchandise_revenue_brl), 0::numeric) AS merchandise_revenue_brl
    FROM dw.v_olist_sales_lines sales
    CROSS JOIN filters f
    WHERE sales.source_order_status = 'delivered'
      AND sales.source_order_id IS NOT NULL
      AND (f.date_from IS NULL OR sales.purchase_date >= f.date_from)
      AND (f.date_to IS NULL OR sales.purchase_date <= f.date_to)
      AND (f.product_category IS NULL OR sales.product_category = f.product_category)
    GROUP BY sales.purchase_date
)
SELECT
    purchase_date,
    order_count,
    units_sold,
    merchandise_revenue_brl,
    ROUND(merchandise_revenue_brl / NULLIF(order_count, 0), 2) AS avg_order_value_brl
FROM daily
ORDER BY purchase_date ASC;
