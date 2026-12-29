-- Fingerprint of one PostgreSQL database (OPS-12, devops/backup/): one tab-separated line per object, the same
-- on a source and on a correct restore of it, so the two can be compared with `diff`. Read-only: SELECTs only,
-- in one READ ONLY transaction.
--   kind <TAB> name <TAB> value
-- table      schema.table   "<rows> <md5 of the sorted md5s of every row>": no primary key needed, row order free
-- the rest   definitions (md5), validity, owners and grants, sequence values, extensions, roles (with a hash of
--            the password hash, so a restore that lost the passwords shows up)
-- Not compared: OIDs, statistics, physical layout, and the HNSW graph itself (a restore rebuilds it; its definition
-- and validity are compared).
\set ON_ERROR_STOP on
\pset format unaligned
\pset tuples_only on
\pset fieldsep '\t'
\pset pager off
-- The text form of every value must not depend on the session.
SET TimeZone = 'UTC';
SET DateStyle = 'ISO, YMD';
SET IntervalStyle = 'postgres';
SET extra_float_digits = 1;
SET bytea_output = 'hex';
SET search_path = pg_catalog;

-- One read-only snapshot for every query below (the \gexec ones too): nothing can be written, and the counts,
-- checksums and definitions all describe the same moment.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
-- User schemas are the ones not matching '^pg_' or 'information_schema'. Objects that belong to an extension
-- (pgvector's functions, types, operators) are compared as the extension's version (pg_depend deptype 'e').

SELECT 'server', 'major_version', current_setting('server_version_num')::int / 10000;
SELECT 'database', current_database(),
       concat_ws(' ', pg_encoding_to_char(encoding), datcollate, datctype, pg_get_userbyid(datdba), datacl::text)
FROM pg_database WHERE datname = current_database();
SELECT 'extension', extname, extversion || ' in ' || extnamespace::regnamespace FROM pg_extension ORDER BY 2;
SELECT 'schema', nspname, concat_ws(' ', pg_get_userbyid(nspowner), nspacl::text)
FROM pg_namespace WHERE oid IN (SELECT oid FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema') ORDER BY 2;

SELECT 'relation', n.nspname || '.' || c.relname,
       concat_ws(' ', c.relkind, c.relpersistence, pg_get_userbyid(c.relowner), c.relacl::text)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace AND n.oid IN (SELECT oid FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema')
WHERE c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
  AND NOT EXISTS (SELECT 1 FROM pg_depend e WHERE e.deptype = 'e' AND e.classid = 'pg_class'::regclass AND e.objid = c.oid)
ORDER BY 2;

SELECT 'column', n.nspname || '.' || c.relname || '.' || a.attname,
       concat_ws(' ', format_type(a.atttypid, a.atttypmod), CASE WHEN a.attnotnull THEN 'not-null' END,
                 md5(coalesce(pg_get_expr(d.adbin, d.adrelid), '')))
FROM pg_attribute a
JOIN pg_class c ON c.oid = a.attrelid
JOIN pg_namespace n ON n.oid = c.relnamespace AND n.oid IN (SELECT oid FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema')
LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
WHERE a.attnum > 0 AND NOT a.attisdropped AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
ORDER BY 2;

SELECT 'index', n.nspname || '.' || c.relname,
       md5(pg_get_indexdef(i.indexrelid)) || CASE WHEN i.indisvalid THEN ' valid' ELSE ' INVALID' END
FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_namespace n ON n.oid = c.relnamespace AND n.oid IN (SELECT oid FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema')
ORDER BY 2;

-- Two lines per constraint. `constraint` (compared strictly): the type, the columns, and the definition with the
-- common casts and all parentheses removed. Needed because PostgreSQL does not print every expression back the
-- way it parses it: Backend's `status IN (...)` CHECKs on varchar columns print as
-- `ARRAY['a'::character varying, ...]::text[]` before a dump and `ARRAY[('a'::character varying)::text, ...]`
-- after the restore, which is the same rule. `constraint_text` (the exact text): restore.sh lists every one that
-- changed, as a note for a person to read, and does not fail on it.
SELECT 'constraint', n.nspname || '.' || coalesce(r.relname, t.typname) || '.' || con.conname,
       concat_ws(' ', con.contype::text, con.conkey::text, md5(regexp_replace(regexp_replace(pg_get_constraintdef(con.oid),
           '::(character varying|character|text|integer|bigint|smallint|numeric|boolean|uuid|jsonb|json|real|double precision|date|timestamp with time zone|timestamp without time zone)(\[\])?',
           '', 'g'), '[()[:space:]]', '', 'g')), CASE WHEN NOT con.convalidated THEN 'not-validated' END)
FROM pg_constraint con
JOIN pg_namespace n ON n.oid = con.connamespace AND n.oid IN (SELECT oid FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema')
LEFT JOIN pg_class r ON r.oid = con.conrelid
LEFT JOIN pg_type t ON t.oid = con.contypid
ORDER BY 2;
SELECT 'constraint_text', n.nspname || '.' || coalesce(r.relname, t.typname) || '.' || con.conname,
       pg_get_constraintdef(con.oid)
FROM pg_constraint con
JOIN pg_namespace n ON n.oid = con.connamespace AND n.oid IN (SELECT oid FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema')
LEFT JOIN pg_class r ON r.oid = con.conrelid
LEFT JOIN pg_type t ON t.oid = con.contypid
ORDER BY 2;

SELECT 'view', n.nspname || '.' || c.relname, md5(pg_get_viewdef(c.oid))
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace AND n.oid IN (SELECT oid FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema')
WHERE c.relkind IN ('v', 'm')
ORDER BY 2;

SELECT 'function', n.nspname || '.' || p.proname || '(' || pg_get_function_identity_arguments(p.oid) || ')',
       concat_ws(' ', md5(pg_get_functiondef(p.oid)), pg_get_userbyid(p.proowner), p.proacl::text)
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace AND n.oid IN (SELECT oid FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema')
WHERE p.prokind IN ('f', 'p')
  AND NOT EXISTS (SELECT 1 FROM pg_depend e WHERE e.deptype = 'e' AND e.classid = 'pg_proc'::regclass AND e.objid = p.oid)
ORDER BY 2;

SELECT 'trigger', n.nspname || '.' || c.relname || '.' || tg.tgname, md5(pg_get_triggerdef(tg.oid))
FROM pg_trigger tg JOIN pg_class c ON c.oid = tg.tgrelid JOIN pg_namespace n ON n.oid = c.relnamespace AND n.oid IN (SELECT oid FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema')
WHERE NOT tg.tgisinternal
ORDER BY 2;

SELECT 'type', n.nspname || '.' || t.typname, t.typtype::text || ' ' || md5(coalesce(
           (SELECT string_agg(e.enumlabel, ',' ORDER BY e.enumsortorder) FROM pg_enum e WHERE e.enumtypid = t.oid), ''))
FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace AND n.oid IN (SELECT oid FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema')
WHERE t.typtype IN ('e', 'd')
  AND NOT EXISTS (SELECT 1 FROM pg_depend e WHERE e.deptype = 'e' AND e.classid = 'pg_type'::regclass AND e.objid = t.oid)
ORDER BY 2;

SELECT 'sequence', schemaname || '.' || sequencename, coalesce(last_value::text, 'unused')
FROM pg_sequences WHERE schemaname !~ '^pg_' AND schemaname <> 'information_schema'
ORDER BY 2;

SELECT 'default_acl', coalesce(defaclnamespace::regnamespace::text, '*') || ' ' || pg_get_userbyid(defaclrole)
       || ' ' || defaclobjtype::text, defaclacl::text
FROM pg_default_acl ORDER BY 2, 3;

-- Roles are cluster-wide (pg_dumpall --globals-only). pg_authid needs a superuser: the local `skillforge` is one.
SELECT 'role', rolname,
       concat_ws(' ', CASE WHEN rolsuper THEN 'superuser' END, CASE WHEN rolcanlogin THEN 'login' END,
                 CASE WHEN rolcreatedb THEN 'createdb' END, CASE WHEN rolcreaterole THEN 'createrole' END,
                 CASE WHEN rolreplication THEN 'replication' END, CASE WHEN rolbypassrls THEN 'bypassrls' END,
                 'connlimit=' || rolconnlimit, 'password=' || left(md5(coalesce(rolpassword, '')), 12))
FROM pg_authid WHERE rolname !~ '^pg_'
ORDER BY 2;
SELECT 'membership', pg_get_userbyid(m.member) || ' in ' || pg_get_userbyid(m.roleid),
       concat_ws(' ', CASE WHEN m.admin_option THEN 'admin' END, CASE WHEN m.inherit_option THEN 'inherit' END,
                 CASE WHEN m.set_option THEN 'set' END)
FROM pg_auth_members m
WHERE pg_get_userbyid(m.roleid) !~ '^pg_' OR pg_get_userbyid(m.member) !~ '^pg_'
ORDER BY 2;

-- Every row of every table: count and checksum. md5 per row, sorted, then md5 of the whole: the result does not
-- depend on the physical order, and two tables only match when they hold the same multiset of rows.
SELECT format(
    $q$SELECT 'table', %L, count(*) || ' ' || md5(coalesce(string_agg(h, '' ORDER BY h), '')) FROM (SELECT md5(t::text) AS h FROM ONLY %I.%I t) s$q$,
    n.nspname || '.' || c.relname, n.nspname, c.relname)
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace AND n.oid IN (SELECT oid FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema')
WHERE c.relkind IN ('r', 'm')
  AND NOT EXISTS (SELECT 1 FROM pg_depend e WHERE e.deptype = 'e' AND e.classid = 'pg_class'::regclass AND e.objid = c.oid)
ORDER BY n.nspname, c.relname
\gexec
COMMIT;
