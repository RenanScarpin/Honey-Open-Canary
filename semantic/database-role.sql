\set ON_ERROR_STOP on
\getenv semantic_password SEMANTIC_DB_PASSWORD
SELECT length(:'semantic_password') > 0 AS password_supplied \gset
\if :password_supplied
\else
    \echo 'Set SEMANTIC_DB_PASSWORD before administrative role setup.'
    \quit 3
\endif

-- Administrative access setup only: no tables, schemas, functions, or extensions are changed.
BEGIN;

SELECT 'CREATE ROLE honey_semantic LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'honey_semantic')
\gexec

ALTER ROLE honey_semantic WITH LOGIN PASSWORD :'semantic_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
ALTER ROLE honey_semantic SET default_transaction_read_only = on;
ALTER ROLE honey_semantic SET statement_timeout = '15s';
ALTER ROLE honey_semantic SET lock_timeout = '3s';
GRANT CONNECT ON DATABASE :"db" TO honey_semantic;
GRANT USAGE ON SCHEMA public TO honey_semantic;
-- Reset the dedicated reader's table grants, including grants from older mappings.
-- This also works when previously published tables no longer exist.
REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM honey_semantic;
GRANT SELECT ON public.auth, public.sessions, public.clients,
    public.input, public.ttylog, public.downloads, public.keyfingerprints TO honey_semantic;

COMMIT;
