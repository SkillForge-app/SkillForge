#!/bin/sh
# One-shot (compose.scraping.yaml `scraping-db-init`): the crawler's own database role, least privilege.
# Runs on every `up` and is idempotent: it creates `skillforge_crawler` if it is missing, sets its password
# from the secret file (so a new secret takes effect on the next `up`), and re-applies its grants, so a table
# Data Engineering adds to `knowledge` is granted the next time it runs.
#
# skillforge_crawler gets:
#   CONNECT on the database, USAGE on schema knowledge;
#   SELECT, INSERT, UPDATE, DELETE on every TABLE in knowledge (DE's crawler, pipeline and daily jobs write them);
#   SELECT on every VIEW in knowledge (no writes through the views AI reads);
#   USAGE, SELECT on the schema's sequences (none today).
# and nothing else: no superuser, CREATEDB, CREATEROLE, REPLICATION or BYPASSRLS, no CREATE on any schema, no
# membership of another role (any is revoked), no TRUNCATE, no access to Backend's tables in public, at most
# 10 connections. Runs as the database owner (PGPASSWORD from .env, as `migrate` does); the crawler password
# comes from /run/secrets/scraping_db_password and is never printed.
set -eu

secret=/run/secrets/scraping_db_password
if [ ! -s "${secret}" ]; then
  echo "scraping-db-init: ${secret} is missing or empty (devops/scraping/scraping.sh secrets)" >&2
  exit 78
fi
case "$(head -n 1 "${secret}" | tr -d '\r\n')" in
  *[!A-Za-z0-9]*) echo "scraping-db-init: the password must be letters and digits only" >&2; exit 78 ;;
esac

psql -v ON_ERROR_STOP=1 --no-psqlrc --quiet <<'SQL'
\set crawler_password `head -n 1 /run/secrets/scraping_db_password | tr -d '\r\n'`

DO $$
BEGIN
    IF to_regnamespace('knowledge') IS NULL THEN
        RAISE EXCEPTION 'schema knowledge not found: the database was initialised without data/db/ (devops/compose.md)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'skillforge_crawler') THEN
        CREATE ROLE skillforge_crawler;
    END IF;
END
$$;

ALTER ROLE skillforge_crawler WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
    NOINHERIT CONNECTION LIMIT 10 PASSWORD :'crawler_password';
\unset crawler_password
ALTER ROLE skillforge_crawler SET search_path = knowledge, public;

SELECT format('REVOKE %I FROM skillforge_crawler', r.rolname)
FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid
WHERE m.member = 'skillforge_crawler'::regrole
\gexec

SELECT format('REVOKE ALL ON DATABASE %I FROM skillforge_crawler', current_database()) \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO skillforge_crawler', current_database()) \gexec
REVOKE ALL ON SCHEMA public FROM skillforge_crawler;
REVOKE ALL ON SCHEMA knowledge FROM skillforge_crawler;
GRANT USAGE ON SCHEMA knowledge TO skillforge_crawler;

REVOKE ALL ON ALL TABLES IN SCHEMA knowledge FROM skillforge_crawler;
SELECT format('GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE %I.%I TO skillforge_crawler', schemaname, tablename)
FROM pg_tables WHERE schemaname = 'knowledge' ORDER BY tablename
\gexec
SELECT format('GRANT SELECT ON TABLE %I.%I TO skillforge_crawler', schemaname, viewname)
FROM pg_views WHERE schemaname = 'knowledge' ORDER BY viewname
\gexec
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA knowledge TO skillforge_crawler;

-- What the role can do now, for the log: one line per table or view.
\pset tuples_only on
\pset format unaligned
SELECT 'scraping-db-init: ' || c.relkind::text || ' knowledge.' || c.relname || ': '
       || concat_ws(',',
            CASE WHEN has_table_privilege('skillforge_crawler', c.oid, 'SELECT') THEN 'select' END,
            CASE WHEN has_table_privilege('skillforge_crawler', c.oid, 'INSERT') THEN 'insert' END,
            CASE WHEN has_table_privilege('skillforge_crawler', c.oid, 'UPDATE') THEN 'update' END,
            CASE WHEN has_table_privilege('skillforge_crawler', c.oid, 'DELETE') THEN 'delete' END)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'knowledge' AND c.relkind IN ('r', 'v', 'p')
ORDER BY c.relname;
SQL
echo "scraping-db-init: skillforge_crawler is ready"
