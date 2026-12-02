-- Used by both Flyway and the Docker Compose bootstrap.
CREATE OR REPLACE VIEW dw.v_olist_sales_lines AS
SELECT
    f.order_id AS sales_line_id,
    NULLIF(BTRIM(b.payload #>> '{source,source_order_id}'), '') AS source_order_id,
    NULLIF(BTRIM(b.payload #>> '{source,source_order_item_id}'), '') AS source_order_item_id,
    NULLIF(BTRIM(b.payload #>> '{source,source_order_status}'), '') AS source_order_status,
    d.full_date AS purchase_date,
    f.product_key,
    p.product_category,
    f.quantity,
    (f.price - f.discount + f.tax) * f.quantity AS merchandise_revenue_brl,
    f.batch_id
FROM dw.fact_sales f
JOIN silver.orders_clean s ON s.silver_id = f.silver_id
JOIN bronze.orders_raw b ON b.bronze_id = s.bronze_id
JOIN dw.dim_date d ON d.date_key = f.date_key
JOIN dw.dim_product p ON p.product_key = f.product_key
WHERE b.payload #>> '{source,dataset}' = 'olist';
