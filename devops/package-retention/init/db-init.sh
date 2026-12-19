#!/bin/sh
# One-shot (compose.package-retention.yaml `package-retention-db-init`): the package retention job's own database role.
# Runs on every `up` and is idempotent: it creates `skillforge_package_retention` if it is missing, sets its password
# from the secret file (a new secret takes effect on the next `up`), and re-applies its rights from scratch.
#
# skillforge_package_retention gets CONNECT, USAGE on schema public, and SELECT on the COLUMNS listed in
# `retention_columns` below: the ones the job reads in Backend's tables (devops/package-retention/package_retention.py,
# SQL_*). Not the specs, checksums, reasons, users or anything else. No write right on any table. Its transactions are
# read-only by default (default_transaction_read_only); the job plans in a READ ONLY transaction, and opens a READ
# WRITE one per key, under Backend's advisory lock (140014, which any role may take), only to read that skill again and
# call Backend's SECURITY DEFINER function public.report_package_deletion. Nothing else: no superuser,
# CREATEDB, CREATEROLE, REPLICATION or BYPASSRLS, no CREATE on any schema, no membership of another role, no other
# SECURITY DEFINER function, at most 4 connections (a run uses one at a time; two runs racing on Backend's lock, a
# scheduled one and one by hand, each need one, plus a backend still closing after a run moved on).
#
# EXECUTE on report_package_deletion is Backend's grant, not this file's: Backend's backend/scripts/retention_permissions.sql
# (#146), which the next one-shot, package-retention-backend-grant (init/backend-grant.sh), runs as the database owner
# AFTER this file has created the role (it names the role); nobody runs it by hand. This file keeps that grant (it
# revokes every other function right) and says on its last line whether it is there yet. Without it, every run of the
# job exits 1 and deletes nothing.
#
# Backend's tables must exist with the retention columns (Backend's migrations be_retention_metadata, #123,
# be_retention_state, and be_retention_hold, #156): run `migrate` first. skills.retention_hold is also in Backend's own
# grant (retention_permissions.sql, #156); it is listed here too, so the role can read it between the two one-shots. Runs as the database owner (PGPASSWORD from .env, as `migrate` does); the role's password comes from
# /run/secrets/package_retention_db_password and is never printed.
set -eu

secret=/run/secrets/package_retention_db_password
if [ ! -s "${secret}" ]; then
  echo "package-retention-db-init: ${secret} is missing or empty (devops/package-retention/package-retention.sh secrets)" >&2
  exit 78
fi
case "$(head -n 1 "${secret}" | tr -d '\r\n')" in
  *[!A-Za-z0-9]*) echo "package-retention-db-init: the password must be letters and digits only" >&2; exit 78 ;;
esac

psql -v ON_ERROR_STOP=1 --no-psqlrc --quiet <<'SQL'
\set role_password `head -n 1 /run/secrets/package_retention_db_password | tr -d '\r\n'`

-- ------------------------------------------------------------------ the list (the only place to change)
-- Backend's tables in schema public, at Backend 6a50c3e (backend/app/db/models.py; migrations be14_* and be_retention_*).
-- Backend owns every value here: retention_successful and retention_in_use are read as Backend wrote them.
CREATE TEMP TABLE retention_columns (relname text, attname text, PRIMARY KEY (relname, attname));
INSERT INTO retention_columns VALUES
    ('skills', 'id'),
    ('skills', 'taken_down_at'),
    ('skills', 'retention_hold'),
    ('skill_versions', 'id'),
    ('skill_versions', 'skill_id'),
    ('skill_versions', 'version_number'),
    ('skill_versions', 'retention_successful'),
    ('skill_versions', 'retention_in_use'),
    ('packages', 'id'),
    ('packages', 'skill_version_id'),
    ('packages', 'target_platform'),
    ('packages', 'storage_key'),
    ('packages', 'deletion_status'),
    ('packages', 'pending_deletion_at');

DO $$
DECLARE
    missing text;
BEGIN
    SELECT string_agg(l.relname || '.' || l.attname, ', ' ORDER BY l.relname, l.attname) INTO missing
    FROM retention_columns l
    WHERE NOT EXISTS (
        SELECT 1 FROM pg_attribute a
        WHERE a.attrelid = to_regclass(format('public.%I', l.relname)) AND a.attname = l.attname AND NOT a.attisdropped);
    IF missing IS NOT NULL THEN
        RAISE EXCEPTION 'Backend''s tables are missing or older than its retention migrations (be_retention_metadata, be_retention_state, be_retention_hold): % not found. Run migrate first.', missing;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'skillforge_package_retention') THEN
        CREATE ROLE skillforge_package_retention;
    END IF;
END
$$;

ALTER ROLE skillforge_package_retention WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
    NOINHERIT CONNECTION LIMIT 4 PASSWORD :'role_password';
\unset role_password
ALTER ROLE skillforge_package_retention SET default_transaction_read_only = on;
ALTER ROLE skillforge_package_retention SET statement_timeout = '120s';
ALTER ROLE skillforge_package_retention SET search_path = public;

SELECT format('REVOKE %I FROM skillforge_package_retention', r.rolname)
FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid
WHERE m.member = 'skillforge_package_retention'::regrole
\gexec

SELECT format('REVOKE ALL ON DATABASE %I FROM skillforge_package_retention', current_database()) \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO skillforge_package_retention', current_database()) \gexec

-- ------------------------------------------------------------------ every schema: nothing, from scratch
-- Rights given by an older version of this file, or by hand, do not survive: tables, sequences, functions, column
-- rights, in every schema but the system ones.
SELECT format('REVOKE ALL ON SCHEMA %I FROM skillforge_package_retention', n.nspname)
FROM pg_namespace n WHERE n.nspname NOT LIKE 'pg\_%' AND n.nspname <> 'information_schema'
\gexec
SELECT format('REVOKE ALL ON ALL TABLES IN SCHEMA %I FROM skillforge_package_retention', n.nspname)
FROM pg_namespace n WHERE n.nspname NOT LIKE 'pg\_%' AND n.nspname <> 'information_schema'
\gexec
SELECT format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA %I FROM skillforge_package_retention', n.nspname)
FROM pg_namespace n WHERE n.nspname NOT LIKE 'pg\_%' AND n.nspname <> 'information_schema'
\gexec
SELECT format('REVOKE ALL (%I) ON TABLE %s FROM skillforge_package_retention', a.attname, c.oid::regclass)
FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname NOT LIKE 'pg\_%' AND n.nspname <> 'information_schema' AND a.attnum > 0 AND NOT a.attisdropped
  AND a.attacl::text LIKE '%skillforge_package_retention=%'
\gexec
-- Function rights given straight to the role: all revoked but Backend's grant on report_package_deletion.
SELECT format('REVOKE ALL ON FUNCTION %s FROM skillforge_package_retention', p.oid::regprocedure)
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname NOT LIKE 'pg\_%' AND n.nspname <> 'information_schema'
  AND p.proacl::text LIKE '%skillforge_package_retention=%'
  AND p.oid IS DISTINCT FROM to_regprocedure('public.report_package_deletion(uuid, uuid, text)')
\gexec

-- ------------------------------------------------------------------ public: USAGE, and the listed columns
GRANT USAGE ON SCHEMA public TO skillforge_package_retention;
DO $$
BEGIN
    -- CREATE can still come through PUBLIC (a database made from a PostgreSQL 14 or older template): refuse.
    IF has_schema_privilege('skillforge_package_retention', 'public', 'CREATE') THEN
        RAISE EXCEPTION 'skillforge_package_retention can CREATE in schema public (through PUBLIC): REVOKE CREATE ON SCHEMA public FROM PUBLIC first';
    END IF;
END
$$;
SELECT format('GRANT SELECT (%s) ON TABLE public.%I TO skillforge_package_retention',
              string_agg(quote_ident(attname), ', ' ORDER BY attname), relname)
FROM retention_columns GROUP BY relname ORDER BY relname
\gexec

-- ------------------------------------------------------------------ the check and the log
DO $$
DECLARE
    extra text;
BEGIN
    -- Write rights from anywhere (PUBLIC included), on any table in public, whole or on a column: there must be none.
    SELECT string_agg(c.relname, ', ') INTO extra
    FROM pg_class c
    WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p', 'v', 'm')
      AND (has_table_privilege('skillforge_package_retention', c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE')
        OR has_any_column_privilege('skillforge_package_retention', c.oid, 'INSERT, UPDATE'));
    IF extra IS NOT NULL THEN
        RAISE EXCEPTION 'skillforge_package_retention can still write to: % (granted to PUBLIC?)', extra;
    END IF;
    -- A SECURITY DEFINER function runs with its owner's rights: report_package_deletion is the only one it may call.
    SELECT string_agg(p.oid::regprocedure::text, ', ') INTO extra
    FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE p.prosecdef AND n.nspname NOT LIKE 'pg\_%' AND n.nspname <> 'information_schema'
      AND p.oid IS DISTINCT FROM to_regprocedure('public.report_package_deletion(uuid, uuid, text)')
      AND has_function_privilege('skillforge_package_retention', p.oid, 'EXECUTE');
    IF extra IS NOT NULL THEN
        RAISE EXCEPTION 'skillforge_package_retention can execute SECURITY DEFINER function(s) other than report_package_deletion: % (EXECUTE granted to PUBLIC?)', extra;
    END IF;
END
$$;
\pset tuples_only on
\pset format unaligned
-- What the role can read now: one line per table in public where it can read anything.
SELECT 'package-retention-db-init: public.' || c.relname || ': select ('
       || string_agg(a.attname, ',' ORDER BY a.attnum) || ')'
FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p', 'v', 'm')
  AND has_column_privilege('skillforge_package_retention', c.oid, a.attnum, 'SELECT')
GROUP BY c.relname ORDER BY c.relname;
SELECT 'package-retention-db-init: ' || CASE
    WHEN to_regprocedure('public.report_package_deletion(uuid, uuid, text)') IS NULL
        THEN 'report_package_deletion is not installed (Backend''s migration be_retention_results, #146): every run skips (exit 0, nothing deleted) until it is'
    WHEN has_function_privilege('skillforge_package_retention', 'public.report_package_deletion(uuid, uuid, text)', 'EXECUTE')
        THEN 'report_package_deletion: execute (Backend''s grant)'
    ELSE 'report_package_deletion: NOT GRANTED YET: package-retention-backend-grant runs Backend''s backend/scripts/retention_permissions.sql next; the job exits 1 until then'
END;
SQL
echo "package-retention-db-init: skillforge_package_retention is ready (no table writes)"
