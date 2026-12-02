-- core/db/roles/adopt_ownership.sql
-- Baseline adoption for legacy init.sql databases BEFORE Flyway runs V7/V8.
--
-- Purpose: transfer ownership of all pre-existing application objects to
-- warehouse_migrator so that Flyway can subsequently manage them.
--
-- IMPORTANT: This script intentionally transfers OWNERSHIP ONLY. It does NOT
-- grant runtime privileges on reporting views that do not exist yet on
-- legacy V1-V6 init.sql databases. Grants are applied later via
-- configure_warehouse.sql once the schema is fully migrated.

\set ON_ERROR_STOP on

BEGIN;

-- Adopt the application schemas. Table ownership also transfers its owned sequences.
ALTER SCHEMA bronze OWNER TO warehouse_migrator;
ALTER SCHEMA silver OWNER TO warehouse_migrator;
ALTER SCHEMA dw     OWNER TO warehouse_migrator;
ALTER SCHEMA etl    OWNER TO warehouse_migrator;
ALTER SCHEMA dq     OWNER TO warehouse_migrator;

-- Transfer ownership of every existing table / partitioned table / view that is
-- not already owned by warehouse_migrator.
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

COMMIT;
