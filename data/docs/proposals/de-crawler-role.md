# Proposal: the database role of the crawler (`skillforge_crawler`), for staging and production

Status: **draft, 12 December 2026. A proposal only: nothing is applied, and no file under `db/` or `devops/` is changed.** Asked by DevOps with the scraping
network (OPS-09, PR #100, merged into `DevOps` on 12 December). **The migration itself is Backend's** (they own the shared database and its migrations);
this file is what DE asks them to run. Tested on a throwaway database by `data/tests/test_crawler_role.py`, which reads the SQL below.

## What exists today

`devops/scraping/init/db-init.sh` (on `DevOps`) creates the role for the local stack on every `up`: `skillforge_crawler`, with these rights and no others.

| | Right |
|---|---|
| database | `CONNECT`, at most 10 connections |
| schema `knowledge` | `USAGE` (no `CREATE`) |
| every table of `knowledge` | `SELECT`, `INSERT`, `UPDATE`, `DELETE` (no `TRUNCATE`) |
| every view of `knowledge` | `SELECT` |
| the sequences of `knowledge` | `USAGE`, `SELECT` |
| schema `public` | nothing (so none of Backend's tables) |
| the role | login, not a superuser, no `CREATEDB`, `CREATEROLE`, `REPLICATION` or `BYPASSRLS`, member of no role, `search_path = knowledge, public` |

A staging or production database has no `db-init.sh` (it is a compose service). The SQL below is the same, as a file to run once and again after a
table is added.

## One difference: not the quarantine tables

`db-init.sh` grants on **every** table that is in `knowledge` when it runs. The quarantine proposal (`de-quarantine-injection-chunks.md`) adds tables
there. A role that may write `quarantine_reviews` and `quarantine_blocks` could **forge a decision**: by the rule of `guard_quarantine_block()` in that proposal,
a status change is allowed when the newest log row says the same (read from the SQL, not tried). The crawler has no reason to touch them, so **the SQL below leaves out every table whose
name has `quarantine` in it**, and `db-init.sh` should do the same before those tables are applied: **for DevOps**.

## Not in the file

- **No password.** The role is created with no password, so it cannot log in until one is set. Set it from the secret store, outside any file:
  `ALTER ROLE skillforge_crawler PASSWORD ...` typed in a session or sent by the migration tool from its secret, never written in the repository or a log.
- The role of the AI reviewer, and who runs the quarantine functions: `de-quarantine-injection-chunks.md`.

## Proposed SQL

```sql
-- Safe to run again: it creates the role if it is missing and sets the same rights every time (a table added to `knowledge` is granted).
DO $$
BEGIN
    IF to_regnamespace('knowledge') IS NULL THEN
        RAISE EXCEPTION 'schema knowledge not found';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'skillforge_crawler') THEN
        CREATE ROLE skillforge_crawler;                       -- no password here: see "Not in the file"
    END IF;
END
$$;

ALTER ROLE skillforge_crawler WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT CONNECTION LIMIT 10;
ALTER ROLE skillforge_crawler SET search_path = knowledge, public;

DO $$
DECLARE
    r record;
BEGIN
    FOR r IN SELECT ro.rolname FROM pg_auth_members m JOIN pg_roles ro ON ro.oid = m.roleid WHERE m.member = 'skillforge_crawler'::regrole LOOP
        EXECUTE format('REVOKE %I FROM skillforge_crawler', r.rolname);                       -- a member of no role
    END LOOP;
    EXECUTE format('REVOKE ALL ON DATABASE %I FROM skillforge_crawler', current_database());
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO skillforge_crawler', current_database());
END
$$;

REVOKE ALL ON SCHEMA public FROM skillforge_crawler;
REVOKE ALL ON SCHEMA knowledge FROM skillforge_crawler;
GRANT USAGE ON SCHEMA knowledge TO skillforge_crawler;

REVOKE ALL ON ALL TABLES IN SCHEMA knowledge FROM skillforge_crawler;
DO $$
DECLARE
    r record;
BEGIN
    -- Tables: read and write, but not the quarantine tables (see "One difference").
    FOR r IN SELECT schemaname, tablename FROM pg_tables WHERE schemaname = 'knowledge' AND tablename NOT LIKE '%quarantine%' ORDER BY tablename LOOP
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE %I.%I TO skillforge_crawler', r.schemaname, r.tablename);
    END LOOP;
    -- Views: read only.
    FOR r IN SELECT schemaname, viewname FROM pg_views WHERE schemaname = 'knowledge' ORDER BY viewname LOOP
        EXECUTE format('GRANT SELECT ON TABLE %I.%I TO skillforge_crawler', r.schemaname, r.viewname);
    END LOOP;
END
$$;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA knowledge TO skillforge_crawler;
```

## What the test checks

On a throwaway database with the schema, the views and the quarantine proposal: every table but the quarantine tables has `SELECT`, `INSERT`, `UPDATE` and
`DELETE` and nothing more; the quarantine tables have no right at all; the views are read only; the quarantine functions cannot be run; no `CREATE` on `knowledge`
or `public`; the role is a plain login with no password, a limit of 10 connections and no membership; the SQL can run again with the same rights; and this
file has no password in it. **Not tried:** a login with the real password, the real staging or production database, Backend's tables (they are not in the
throwaway database), and `db-init.sh` itself.

## Questions

- **DevOps:** `db-init.sh` should leave out the quarantine tables too (above). It also takes `USAGE` on `public` away, and the pipeline's insert of an embedding
  writes `::vector`, a type that lives in `public`: **the crawler's image has no pipeline today**, so it does not matter yet, but a role that runs the
  pipeline would need it.
- **Backend:** run this as a migration for staging and production, and set the password from the secret store. Who owns the role there?
