\set ON_ERROR_STOP on

BEGIN;

-- Adopt only application objects. Table ownership also transfers its owned sequences.
ALTER SCHEMA bronze OWNER TO warehouse_migrator;
ALTER SCHEMA silver OWNER TO warehouse_migrator;
ALTER SCHEMA dw OWNER TO warehouse_migrator;
ALTER SCHEMA etl OWNER TO warehouse_migrator;
ALTER SCHEMA dq OWNER TO warehouse_migrator;

SELECT format(
    'ALTER %s %I.%I OWNER TO warehouse_migrator',
    CASE WHEN c.relkind = 'v' THEN 'VIEW' ELSE 'TABLE' END,
    n.nspname,
    c.relname
)
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p', 'v')
  AND c.relowner <> 'warehouse_migrator'::regrole
  AND (
      n.nspname IN ('bronze', 'silver', 'dw', 'etl', 'dq')
      OR (n.nspname = 'public' AND c.relname IN ('etl_watermark', 'flyway_schema_history'))
  )
ORDER BY c.relkind, n.nspname, c.relname
\gexec

GRANT USAGE ON SCHEMA bronze, silver, dw, etl, dq TO warehouse_etl;
GRANT SELECT, INSERT, UPDATE ON TABLE
    bronze.orders_raw, silver.orders_clean, silver.orders_rejected,
    dw.fact_sales, dw.dim_customer, dw.dim_product, dw.dim_retailer,
    dw.dim_address, dw.dim_payment, dw.dim_date, dw.etl_job_audit, dw.etl_error_records,
    etl.batch_run, dq.check_results, public.etl_watermark
TO warehouse_etl;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA bronze, silver, dw, etl, dq TO warehouse_etl;

-- The view is owned by the migrator and uses the owner's rights to read the lineage.
REVOKE ALL ON ALL TABLES IN SCHEMA bronze, silver, dw, etl, dq FROM warehouse_api;
REVOKE ALL ON SCHEMA bronze, silver, dw, etl, dq FROM warehouse_api;
GRANT USAGE ON SCHEMA dw TO warehouse_api;
GRANT SELECT ON TABLE dw.v_olist_sales_lines TO warehouse_api;

-- The existing dashboard also reports on legacy fact and audit tables.
GRANT USAGE ON SCHEMA dw, etl, dq TO warehouse_dashboard;
GRANT SELECT ON TABLE
    dw.fact_sales, dw.dim_date, dw.dim_product, dw.dim_retailer,
    etl.batch_run, dq.check_results
TO warehouse_dashboard;
GRANT SELECT (customer_key, customer_name) ON dw.dim_customer TO warehouse_dashboard;

COMMIT;
