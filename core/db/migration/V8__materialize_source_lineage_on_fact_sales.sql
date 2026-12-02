-- Materialize source lineage columns onto dw.fact_sales and remove
-- Bronze/Silver dependencies from dw.v_olist_sales_lines.
-- Safe for empty databases and existing databases created by V7.

-- Step 1: Add nullable lineage columns to the Gold fact table.
ALTER TABLE dw.fact_sales
    ADD COLUMN IF NOT EXISTS source_dataset TEXT,
    ADD COLUMN IF NOT EXISTS source_order_id TEXT,
    ADD COLUMN IF NOT EXISTS source_order_item_id TEXT,
    ADD COLUMN IF NOT EXISTS source_order_status TEXT;

-- Step 2: Backfill existing Gold rows from Silver + Bronze lineage.
UPDATE dw.fact_sales f
SET source_dataset = NULLIF(BTRIM(b.payload #>> '{source,dataset}'), ''),
    source_order_id = NULLIF(BTRIM(b.payload #>> '{source,source_order_id}'), ''),
    source_order_item_id = NULLIF(BTRIM(b.payload #>> '{source,source_order_item_id}'), ''),
    source_order_status = NULLIF(BTRIM(b.payload #>> '{source,source_order_status}'), '')
FROM silver.orders_clean s
JOIN bronze.orders_raw b ON b.bronze_id = s.bronze_id
WHERE f.silver_id = s.silver_id
  AND f.source_dataset IS NULL;

-- Step 3: Add targeted partial indexes for the materialized lineage columns.
CREATE INDEX IF NOT EXISTS idx_fact_sales_source_dataset
    ON dw.fact_sales (source_dataset)
    WHERE source_dataset IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_fact_sales_olist_delivered_date_product
    ON dw.fact_sales (date_key, product_key)
    WHERE source_dataset = 'olist'
      AND source_order_status = 'delivered'
      AND source_order_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_fact_sales_source_order_id
    ON dw.fact_sales (source_order_id)
    WHERE source_order_id IS NOT NULL;

-- Step 4: Replace the view so it reads ONLY from Gold dimensions/facts.
-- Preserve the exact V7 output column names, order, and types.
CREATE OR REPLACE VIEW dw.v_olist_sales_lines AS
SELECT
    f.order_id AS sales_line_id,
    f.source_order_id,
    f.source_order_item_id,
    f.source_order_status,
    d.full_date AS purchase_date,
    f.product_key,
    p.product_category,
    f.quantity,
    (f.price - f.discount + f.tax) * f.quantity AS merchandise_revenue_brl,
    f.batch_id
FROM dw.fact_sales f
JOIN dw.dim_date d ON d.date_key = f.date_key
JOIN dw.dim_product p ON p.product_key = f.product_key
WHERE f.source_dataset = 'olist';
