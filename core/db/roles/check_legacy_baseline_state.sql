-- core/db/roles/check_legacy_baseline_state.sql
-- Read-only diagnostic for baselining legacy init.sql databases into Flyway.
--
-- Returns a single summary row describing the current on-disk schema state and
-- the recommended baseline version to hand to Flyway, e.g.:
--   flyway -baselineVersion=6 ...
--
-- This script performs no DDL/DML and is safe to run repeatedly.

WITH state AS (
    SELECT
        (to_regclass('public.flyway_schema_history') IS NOT NULL) AS has_flyway_history,
        EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'dw'
              AND table_name = 'dim_customer'
              AND column_name = 'is_current'
        ) AS has_v6_scd2,
        (to_regclass('dw.v_olist_sales_lines') IS NOT NULL) AS has_v7_view,
        EXISTS (
            SELECT 1
            FROM information_schema.columns
            WHERE table_schema = 'dw'
              AND table_name = 'fact_sales'
              AND column_name = 'source_dataset'
        ) AS has_v8_source_columns
)
SELECT
    has_flyway_history,
    has_v6_scd2,
    has_v7_view,
    has_v8_source_columns,
    CASE
        WHEN has_flyway_history THEN 'already_managed'
        WHEN has_v6_scd2 AND has_v7_view AND has_v8_source_columns THEN '8'
        WHEN has_v6_scd2 AND has_v7_view AND NOT has_v8_source_columns THEN '7'
        WHEN has_v6_scd2 AND NOT has_v7_view AND NOT has_v8_source_columns THEN '6'
        ELSE 'manual_review'
    END AS recommended_baseline_version,
    (SELECT COUNT(*) FROM dw.fact_sales)        AS fact_sales_rows,
    (SELECT COUNT(*) FROM silver.orders_clean)  AS silver_clean_rows,
    (SELECT COUNT(*) FROM bronze.orders_raw)    AS bronze_raw_rows
FROM state;
