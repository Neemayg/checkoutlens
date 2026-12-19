-- CheckoutLens database roles, step 1 of 3 (change D, approved 19 Dec 2026).
-- Run by the one-shot `migrate` service as the PostgreSQL superuser, before every migration run.
-- Idempotent: safe to run again; passwords are re-applied from the environment each time.
--
--   superuser    created by the postgres image; used only here and for manual restore/admin.
--   cl_migrator  owns the schema and every table; runs migrations and db/roles/grants.sql.
--   cl_api       the API/dashboard. Reads everything it shows; inserts only what an operator
--                action creates (a queued audit and its job, a review decision).
--   cl_worker    the audit worker. Reads and writes the audit result tables only.
--   cl_backup    read-only (pg_read_all_data), for pg_dump. No password: reachable only over the
--                database container's local socket.
--
-- None of the application roles can create or drop objects, change roles, or read the migration
-- history. Run with: psql -v ON_ERROR_STOP=1 -f bootstrap.sql  (env: POSTGRES_DB,
-- CL_MIGRATOR_DB_PASSWORD, CL_API_DB_PASSWORD, CL_WORKER_DB_PASSWORD).
\set ON_ERROR_STOP on
\getenv dbname POSTGRES_DB
\getenv mig_pw CL_MIGRATOR_DB_PASSWORD
\getenv api_pw CL_API_DB_PASSWORD
\getenv wrk_pw CL_WORKER_DB_PASSWORD

SELECT format('CREATE ROLE %I LOGIN', r)
FROM (VALUES ('cl_migrator'), ('cl_api'), ('cl_worker'), ('cl_backup')) AS v(r)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) \gexec

SELECT format('ALTER ROLE cl_migrator PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS', :'mig_pw') \gexec
SELECT format('ALTER ROLE cl_api PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS', :'api_pw') \gexec
SELECT format('ALTER ROLE cl_worker PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS', :'wrk_pw') \gexec
ALTER ROLE cl_backup PASSWORD NULL NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT pg_read_all_data TO cl_backup;

-- Bounded sessions (review REL-09): a stuck query or an abandoned transaction cannot hold the
-- database for long, and each component has a connection ceiling.
ALTER ROLE cl_api SET statement_timeout = '15s';
ALTER ROLE cl_api SET lock_timeout = '5s';
ALTER ROLE cl_api SET idle_in_transaction_session_timeout = '30s';
ALTER ROLE cl_api CONNECTION LIMIT 40;
ALTER ROLE cl_worker SET statement_timeout = '120s';
ALTER ROLE cl_worker SET lock_timeout = '10s';
ALTER ROLE cl_worker SET idle_in_transaction_session_timeout = '120s';
ALTER ROLE cl_worker CONNECTION LIMIT 10;
ALTER ROLE cl_migrator CONNECTION LIMIT 5;
ALTER ROLE cl_backup CONNECTION LIMIT 3;

SELECT format('ALTER DATABASE %I OWNER TO cl_migrator', :'dbname') \gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'dbname') \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO cl_migrator, cl_api, cl_worker, cl_backup', :'dbname') \gexec

\connect :"dbname"
ALTER SCHEMA public OWNER TO cl_migrator;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO cl_api, cl_worker, cl_backup;

-- A database created before roles existed has tables owned by the superuser: hand them over.
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT c.relname, c.relkind FROM pg_class c
           JOIN pg_namespace n ON n.oid = c.relnamespace
           WHERE n.nspname = 'public' AND c.relkind IN ('r', 'S', 'v', 'p')
             AND pg_get_userbyid(c.relowner) <> 'cl_migrator'
             AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = c.oid AND d.deptype = 'a')
  LOOP
    EXECUTE format('ALTER %s %I.%I OWNER TO cl_migrator',
                   CASE r.relkind WHEN 'S' THEN 'SEQUENCE' WHEN 'v' THEN 'VIEW' ELSE 'TABLE' END,
                   'public', r.relname);
  END LOOP;
END $$;
