\set ON_ERROR_STOP on
\getenv migrator_password POSTGRES_MIGRATOR_PASSWORD
\getenv etl_password POSTGRES_ETL_PASSWORD
\getenv api_password POSTGRES_API_PASSWORD
\getenv dashboard_password POSTGRES_DASHBOARD_PASSWORD

BEGIN;
SET LOCAL password_encryption = 'scram-sha-256';

DO $$
BEGIN
    IF EXISTS (
        SELECT FROM pg_roles
        WHERE rolname IN ('warehouse_migrator', 'warehouse_etl', 'warehouse_api', 'warehouse_dashboard')
          AND (rolsuper OR rolname = current_user)
    ) THEN
        RAISE EXCEPTION 'Warehouse role names must be distinct from administrator accounts';
    END IF;
END;
$$;

SELECT format('CREATE ROLE %I', roles.name)
FROM (VALUES ('warehouse_migrator'), ('warehouse_etl'), ('warehouse_api'), ('warehouse_dashboard')) AS roles(name)
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = roles.name)
\gexec

ALTER ROLE warehouse_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'migrator_password';
ALTER ROLE warehouse_etl LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'etl_password';
ALTER ROLE warehouse_api LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'api_password';
ALTER ROLE warehouse_dashboard LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD :'dashboard_password';

SELECT format('GRANT CONNECT, CREATE ON DATABASE %I TO warehouse_migrator', current_database())
\gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO warehouse_etl, warehouse_api, warehouse_dashboard', current_database())
\gexec
GRANT USAGE, CREATE ON SCHEMA public TO warehouse_migrator;
COMMIT;
