#!/bin/sh
# One-shot (compose.scraping.yaml `scraping-db-init`): the crawler's own database role, least privilege.
# Runs on every `up` and is idempotent: it creates `skillforge_crawler` if it is missing, sets its password
# from the secret file (so a new secret takes effect on the next `up`), and re-applies its grants from scratch.
#
# skillforge_crawler gets, and only from the lists below (opt-in):
#   CONNECT on the database, USAGE on schema knowledge;
#   SELECT, INSERT, UPDATE, DELETE on the knowledge TABLES listed in `crawler_access` (what DE's crawler, pipeline,
#     daily jobs and remove-url write), SELECT on the knowledge VIEWS listed there;
#   USAGE, SELECT on a sequence only when a listed table owns it (none today);
#   EXECUTE on the knowledge FUNCTIONS listed in `crawler_functions`: those Data Engineering revokes from PUBLIC
#     because only the pipeline's role may call them (record_document_version, data/db/schema-draft.sql);
#   USAGE on schema public, for pgvector only (see "public" below).
# A table or view in knowledge that is NOT listed gets nothing: a new table Data Engineering adds stays closed to
# the crawler until DevOps lists it here (on DE's request). Data Engineering's quarantine tables are named in
# `crawler_never` and refused explicitly: the crawler must never write the evidence, the blocks or the review log.
# And nothing else: no superuser, CREATEDB, CREATEROLE, REPLICATION or BYPASSRLS, no CREATE on any schema, no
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

-- ------------------------------------------------------------------ the lists (the only place to change)
-- What the crawler may use in schema knowledge. 'write' = SELECT, INSERT, UPDATE, DELETE; 'read' = SELECT.
-- Who writes what (data/skillforge_data, 12 Dec 2026): crawler/run.py and store.py (crawl_runs, sources,
-- source_domains), pipeline/process.py (documents, chunks, embeddings, active_config), storage/daily.py and
-- takedown.py (deletes in sources, documents, chunks, crawl_runs, and their cascades).
CREATE TEMP TABLE crawler_access (relname text PRIMARY KEY, access text NOT NULL CHECK (access IN ('write', 'read')));
INSERT INTO crawler_access VALUES
    ('sources', 'write'),
    ('source_domains', 'write'),
    ('crawl_runs', 'write'),
    ('documents', 'write'),
    ('chunks', 'write'),
    ('embeddings', 'write'),
    ('active_config', 'write'),
    ('chunk_provenance', 'read'),
    ('retrievable_chunks', 'read'),
    ('knowledge_chunks', 'read');

-- Never, whatever the list above says: Data Engineering's quarantine (data/docs/proposals/
-- de-quarantine-injection-chunks.md, version 5; not applied yet). The blocks, the review log, the evidence and the
-- findings are written by the quarantine functions and the AI reviewer's and purge job's roles, never the crawler.
CREATE TEMP TABLE crawler_never (relname text PRIMARY KEY);
INSERT INTO crawler_never VALUES
    ('quarantine_blocks'),
    ('quarantine_reviews'),
    ('chunk_quarantine'),
    ('quarantine_findings');

-- Knowledge functions the crawler may run although DE revoked EXECUTE from PUBLIC ("grant EXECUTE to the pipeline's
-- role", data/db/schema-draft.sql). pipeline/process.py calls record_document_version() for every fetched page:
-- without it every page fails with "permission denied for function record_document_version". Every overload of a
-- listed name is granted; every other knowledge function gets nothing from this file (PUBLIC's default aside).
CREATE TEMP TABLE crawler_functions (proname text PRIMARY KEY);
INSERT INTO crawler_functions VALUES
    ('record_document_version');

DO $$
DECLARE
    both_lists text;
BEGIN
    IF to_regnamespace('knowledge') IS NULL THEN
        RAISE EXCEPTION 'schema knowledge not found: the database was initialised without data/db/ (devops/compose.md)';
    END IF;
    SELECT string_agg(relname, ', ') INTO both_lists FROM crawler_access JOIN crawler_never USING (relname);
    IF both_lists IS NOT NULL THEN
        RAISE EXCEPTION 'db-init.sh: % is both granted and refused; the quarantine tables are never granted', both_lists;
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

-- ------------------------------------------------------------------ public: pgvector only
-- The `vector` type, its functions (vector_norm in the embeddings CHECK) and its operators live in schema public
-- (data/db/schema-draft.sql: CREATE EXTENSION vector), and DE's pipeline writes `%s::vector`. Resolving them needs
-- USAGE on public, and nothing more: no CREATE, and no right on any table, view or sequence there (Backend's).
-- Granted to the role itself, so it does not depend on PUBLIC's default USAGE (a hardened server may revoke that).
REVOKE ALL ON SCHEMA public FROM skillforge_crawler;
GRANT USAGE ON SCHEMA public TO skillforge_crawler;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM skillforge_crawler;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM skillforge_crawler;
DO $$
BEGIN
    -- CREATE can still come through PUBLIC (a database made from a PostgreSQL 14 or older template): refuse.
    IF has_schema_privilege('skillforge_crawler', 'public', 'CREATE') THEN
        RAISE EXCEPTION 'skillforge_crawler can CREATE in schema public (through PUBLIC): REVOKE CREATE ON SCHEMA public FROM PUBLIC first';
    END IF;
END
$$;

-- ------------------------------------------------------------------ knowledge: the lists, from scratch
REVOKE ALL ON SCHEMA knowledge FROM skillforge_crawler;
GRANT USAGE ON SCHEMA knowledge TO skillforge_crawler;
-- Everything off first (tables, views, sequences, column rights), so a right given by an older version of this
-- file, or by hand, does not survive: what is not listed ends with nothing.
REVOKE ALL ON ALL TABLES IN SCHEMA knowledge FROM skillforge_crawler;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA knowledge FROM skillforge_crawler;
SELECT format('REVOKE ALL (%I) ON TABLE %s FROM skillforge_crawler', a.attname, c.oid::regclass)
FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
WHERE c.relnamespace = 'knowledge'::regnamespace AND a.attnum > 0 AND NOT a.attisdropped
  AND a.attacl::text LIKE '%skillforge_crawler=%'
\gexec

SELECT format('GRANT %s ON TABLE knowledge.%I TO skillforge_crawler',
              CASE l.access WHEN 'write' THEN 'SELECT, INSERT, UPDATE, DELETE' ELSE 'SELECT' END, c.relname)
FROM crawler_access l
JOIN pg_class c ON c.relname = l.relname AND c.relnamespace = 'knowledge'::regnamespace
WHERE c.relkind IN ('r', 'p', 'v', 'm')
  -- A view is never written through, even if it were listed 'write' by mistake.
  AND (l.access = 'read' OR c.relkind IN ('r', 'p'))
ORDER BY c.relname
\gexec
-- Sequences owned by a listed table (serial or identity columns), so its inserts work. None today (uuid keys).
SELECT format('GRANT USAGE, SELECT ON SEQUENCE %s TO skillforge_crawler', s.oid::regclass)
FROM pg_class s
JOIN pg_depend d ON d.classid = 'pg_class'::regclass AND d.objid = s.oid AND d.deptype IN ('a', 'i')
JOIN pg_class t ON t.oid = d.refobjid
JOIN crawler_access l ON l.relname = t.relname AND l.access = 'write'
WHERE s.relkind = 'S' AND t.relnamespace = 'knowledge'::regnamespace
\gexec
-- Functions: the ones listed, from scratch (an EXECUTE given to the role by hand or by an older file goes first).
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA knowledge FROM skillforge_crawler;
SELECT format('GRANT EXECUTE ON FUNCTION %s TO skillforge_crawler', p.oid::regprocedure)
FROM pg_proc p
JOIN crawler_functions f ON f.proname = p.proname
WHERE p.pronamespace = 'knowledge'::regnamespace AND p.prokind = 'f'
ORDER BY 1
\gexec
-- The quarantine tables, by name, once more: nothing on them, even if a table of that name was granted by hand.
SELECT format('REVOKE ALL ON TABLE knowledge.%I FROM skillforge_crawler', n.relname)
FROM crawler_never n
WHERE to_regclass(format('knowledge.%I', n.relname)) IS NOT NULL
\gexec

-- ------------------------------------------------------------------ the log
\pset tuples_only on
\pset format unaligned
-- What the role can do now: one line per table or view in knowledge, listed or not.
SELECT 'scraping-db-init: ' || c.relkind::text || ' knowledge.' || c.relname || ': '
       || coalesce(nullif(concat_ws(',',
            CASE WHEN has_table_privilege('skillforge_crawler', c.oid, 'SELECT') THEN 'select' END,
            CASE WHEN has_table_privilege('skillforge_crawler', c.oid, 'INSERT') THEN 'insert' END,
            CASE WHEN has_table_privilege('skillforge_crawler', c.oid, 'UPDATE') THEN 'update' END,
            CASE WHEN has_table_privilege('skillforge_crawler', c.oid, 'DELETE') THEN 'delete' END), ''), 'nothing')
       || CASE WHEN c.relname IN (SELECT relname FROM crawler_never) THEN ' (quarantine: never)'
               WHEN c.relname NOT IN (SELECT relname FROM crawler_access) THEN ' (not listed in db-init.sh)'
               ELSE '' END
FROM pg_class c
WHERE c.relnamespace = 'knowledge'::regnamespace AND c.relkind IN ('r', 'v', 'p', 'm')
ORDER BY c.relname;
-- A listed name that does not exist: Data Engineering renamed or dropped it, and the list needs the same change.
SELECT 'scraping-db-init: WARNING: knowledge.' || l.relname || ' is listed but does not exist'
FROM crawler_access l
WHERE to_regclass(format('knowledge.%I', l.relname)) IS NULL
ORDER BY l.relname;
SELECT 'scraping-db-init: function ' || p.oid::regprocedure::text || ': '
       || CASE WHEN has_function_privilege('skillforge_crawler', p.oid, 'EXECUTE') THEN 'execute' ELSE 'nothing' END
FROM pg_proc p JOIN crawler_functions f ON f.proname = p.proname
WHERE p.pronamespace = 'knowledge'::regnamespace
ORDER BY 1;
SELECT 'scraping-db-init: WARNING: function knowledge.' || f.proname || ' is listed but does not exist'
FROM crawler_functions f
WHERE NOT EXISTS (SELECT 1 FROM pg_proc p WHERE p.pronamespace = 'knowledge'::regnamespace AND p.proname = f.proname)
ORDER BY 1;
SELECT 'scraping-db-init: schema public: '
       || concat_ws(',', CASE WHEN has_schema_privilege('skillforge_crawler', 'public', 'USAGE') THEN 'usage' END,
                         CASE WHEN has_schema_privilege('skillforge_crawler', 'public', 'CREATE') THEN 'create' END)
       || ' (for the vector type)';
SQL
echo "scraping-db-init: skillforge_crawler is ready"
