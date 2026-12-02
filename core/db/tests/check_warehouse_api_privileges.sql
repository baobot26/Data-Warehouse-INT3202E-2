\set ON_ERROR_STOP on

-- 1. The least-privilege contract must be exercised as the API role itself.
DO $$
BEGIN
    IF NOT (current_user = 'warehouse_api') THEN
        RAISE EXCEPTION 'This test must run as warehouse_api, got %', current_user;
    END IF;
END $$;

-- 2. ALLOWED: the curated view must answer every dashboard query, even when empty.
DO $$
BEGIN
    -- Summary aggregation.
    PERFORM
        COUNT(DISTINCT source_order_id),
        COALESCE(SUM(quantity), 0),
        COALESCE(SUM(merchandise_revenue_brl), 0::numeric)
    FROM dw.v_olist_sales_lines
    WHERE source_order_status = 'delivered'
      AND source_order_id IS NOT NULL;

    -- Daily trend aggregation.
    PERFORM
        purchase_date,
        COUNT(DISTINCT source_order_id),
        COALESCE(SUM(merchandise_revenue_brl), 0::numeric)
    FROM dw.v_olist_sales_lines
    WHERE source_order_status = 'delivered'
      AND source_order_id IS NOT NULL
    GROUP BY purchase_date
    ORDER BY purchase_date ASC;

    -- Categories query.
    PERFORM 1
    FROM (
        SELECT DISTINCT product_category
        FROM dw.v_olist_sales_lines
        WHERE source_order_status = 'delivered'
          AND source_order_id IS NOT NULL
        ORDER BY product_category ASC
    ) AS c;
END $$;

-- 3. DENIED: every other warehouse object / write must raise insufficient_privilege.
DO $$
DECLARE
    denied TEXT[] := ARRAY[
        'SELECT 1 FROM bronze.orders_raw LIMIT 1',
        'SELECT 1 FROM silver.orders_clean LIMIT 1',
        'SELECT 1 FROM silver.orders_rejected LIMIT 1',
        'SELECT 1 FROM dw.fact_sales LIMIT 1',
        'SELECT 1 FROM dw.dim_customer LIMIT 1',
        'SELECT 1 FROM etl.batch_run LIMIT 1',
        'SELECT 1 FROM dq.check_results LIMIT 1',
        'INSERT INTO dw.fact_sales (order_id, quantity, price) VALUES (''priv_test'', 1, 1.00)',
        'DELETE FROM dw.fact_sales WHERE FALSE',
        'UPDATE dw.fact_sales SET quantity = 1 WHERE FALSE',
        'CREATE TABLE dw._warehouse_api_priv_probe (id int)'
    ];
    stmt TEXT;
BEGIN
    FOREACH stmt IN ARRAY denied LOOP
        BEGIN
            EXECUTE stmt;
            RAISE EXCEPTION 'Expected insufficient_privilege for: %', stmt;
        EXCEPTION WHEN insufficient_privilege THEN
            NULL;
        END;
    END LOOP;
END $$;

SELECT 'warehouse_api_least_privilege_ok' AS status;
