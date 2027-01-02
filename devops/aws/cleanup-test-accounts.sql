-- P1-10: a one-off cleanup of the test accounts smoke.sh and integration-check.sh left on staging before they
-- deleted their own accounts (P1-9). Dry run by default: it deletes in one transaction and rolls it back, printing
-- only row counts per table, never an email or an id. -v apply=1 commits the same transaction.
--
--   psql -U skillforge -d skillforge -X -q -v ON_ERROR_STOP=1 -f cleanup-test-accounts.sql             # dry run
--   psql -U skillforge -d skillforge -X -q -v ON_ERROR_STOP=1 -v apply=1 -f cleanup-test-accounts.sql  # delete
--
-- How to run it on staging (AWS CloudShell, nothing copied to the host): the PR that added it.
--
-- Written for the schema staging runs at v0.1.0-rc.4 (Backend ff14b2e, before #223). It stops, nothing deleted, when
-- that schema has changed in a way it doesn't know (a foreign key into the tables it deletes from that it doesn't
-- handle), so it can't run half-right against a later Backend: there, DELETE /auth/me is the way.
--
-- Accounts: exactly the addresses the two scripts make, and nothing else:
--   smoke-<epoch>-<pid>@example.com                           devops/release/smoke.sh
--   integration-check-<epoch>-<pid>@example.com               integration-check.sh's admin for the download link
--   integration-check-<epoch>-<pid>-user@example.com          integration-check.sh's own account
--   integration-check-<epoch>-<pid>-other@example.com         integration-check.sh's second account
--
-- Order: Backend #223's account delete (backend/app/services/account_deletion.py, project_deletion.py), on this
-- schema: per project 1. evaluation_runs on its spec versions or repositories (scores and artifacts cascade),
-- 2. jobs, 3. artifacts, 4. compilation_packages, 5. compilations, 6. design_runs, 7. spec_versions,
-- 8. repositories, 9. projects; then 10. the ratings the accounts gave, 11. skill_requests, 12. oauth_identities,
-- 13. the users. ff14b2e has no optimization_runs, no storage_deletions and no detached skills (skills.user_id is
-- NOT NULL there), so:
--   - it stops, nothing deleted, if one of these accounts owns a skill (the test scripts never make one);
--   - it stops if a project has work queued or running (#223's 409 project_busy);
--   - it stops if it would leave no active administrator (#223's 409 last_admin);
--   - the files of deleted compilation packages stay in the object store: SQL can't delete them. It prints how many
--     and their total size; removing them is a separate, reviewed step.
-- moderation_audit_log.admin_id and skills.taken_down_by keep their plain UUIDs, as #223 leaves them.

\set ON_ERROR_STOP on
\set QUIET on
\if :{?apply}
\else
  \set apply 0
\endif
\pset footer off
\pset tuples_only on
\pset format unaligned
\pset fieldsep '\t'

BEGIN;
-- A row the api or a worker holds: wait 5 s, then fail (nothing deleted) rather than block staging.
SET LOCAL lock_timeout = '5s';

-- The schema check: every foreign key into a table this script deletes from must be one it handles.
DO $$
DECLARE
  unknown text;
BEGIN
  SELECT string_agg(format('%s.%s -> %s', c.conrelid::regclass, a.attname, c.confrelid::regclass), ', ')
    INTO unknown
  FROM pg_constraint c
  JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
  WHERE c.contype = 'f'
    AND c.confrelid::regclass::text IN ('users', 'projects', 'spec_versions', 'repositories', 'compilations',
                                        'evaluation_runs', 'skill_requests')
    AND format('%s.%s', c.conrelid::regclass, a.attname) NOT IN (
      'projects.owner_id', 'ratings.user_id', 'skills.user_id', 'skill_requests.user_id', 'oauth_identities.user_id',
      'spec_versions.project_id', 'repositories.project_id', 'compilations.project_id', 'design_runs.project_id',
      'compilations.spec_version_id', 'design_runs.spec_version_id', 'evaluation_runs.spec_version_id',
      'evaluation_runs.repository_id', 'jobs.compilation_id', 'artifacts.compilation_id',
      'compilation_packages.compilation_id', 'evaluation_scores.run_id', 'evaluation_artifacts.run_id',
      'skills.request_id');
  IF unknown IS NOT NULL THEN
    RAISE EXCEPTION 'cleanup: stopped, nothing deleted: foreign keys this script does not handle (a Backend after ff14b2e? use DELETE /auth/me): %', unknown;
  END IF;
END
$$;

CREATE TEMP TABLE cleanup_users ON COMMIT DROP AS
  SELECT id, role, is_active FROM users
  WHERE email ~ '^smoke-[0-9]+-[0-9]+@example\.com$'
     OR email ~ '^integration-check-[0-9]+-[0-9]+(-user|-other)?@example\.com$';
CREATE TEMP TABLE cleanup_projects ON COMMIT DROP AS
  SELECT id FROM projects WHERE owner_id IN (SELECT id FROM cleanup_users);
-- Locked in id order, users first, as #223 does.
DO $$
BEGIN
  PERFORM 1 FROM users WHERE id IN (SELECT id FROM cleanup_users) ORDER BY id FOR UPDATE;
  PERFORM 1 FROM projects WHERE id IN (SELECT id FROM cleanup_projects) ORDER BY id FOR UPDATE;
END
$$;

CREATE TEMP TABLE cleanup_counts (step int, name text, n bigint) ON COMMIT DROP;

DO $$
DECLARE
  n bigint;
BEGIN
  SELECT count(*) INTO n FROM skills WHERE user_id IN (SELECT id FROM cleanup_users);
  IF n > 0 THEN
    RAISE EXCEPTION 'cleanup: stopped, nothing deleted: these accounts own % skill(s); ff14b2e cannot detach them', n;
  END IF;

  SELECT (SELECT count(*) FROM design_runs
          WHERE project_id IN (SELECT id FROM cleanup_projects) AND status IN ('queued', 'running', 'retry_later'))
       + (SELECT count(*) FROM jobs j JOIN compilations c ON c.id = j.compilation_id
          WHERE c.project_id IN (SELECT id FROM cleanup_projects) AND j.status IN ('queued', 'running'))
       + (SELECT count(*) FROM evaluation_runs e
          WHERE e.status IN ('queued', 'running')
            AND (e.spec_version_id IN (SELECT id FROM spec_versions WHERE project_id IN (SELECT id FROM cleanup_projects))
                 OR e.repository_id IN (SELECT id FROM repositories WHERE project_id IN (SELECT id FROM cleanup_projects))))
    INTO n;
  IF n > 0 THEN
    RAISE EXCEPTION 'cleanup: stopped, nothing deleted: % run(s) or job(s) queued or running in these projects; try later', n;
  END IF;

  IF EXISTS (SELECT 1 FROM cleanup_users WHERE role = 'admin')
     AND NOT EXISTS (SELECT 1 FROM users
                     WHERE role = 'admin' AND is_active AND id NOT IN (SELECT id FROM cleanup_users)) THEN
    RAISE EXCEPTION 'cleanup: stopped, nothing deleted: it would leave no active administrator';
  END IF;
END
$$;

-- What the object store keeps (counted before the rows go).
INSERT INTO cleanup_counts
  SELECT 0, 'package files left in the object store', count(*)
  FROM compilation_packages p JOIN compilations c ON c.id = p.compilation_id
  WHERE c.project_id IN (SELECT id FROM cleanup_projects);
INSERT INTO cleanup_counts
  SELECT 0, 'their bytes', coalesce(sum(p.size_bytes), 0)
  FROM compilation_packages p JOIN compilations c ON c.id = p.compilation_id
  WHERE c.project_id IN (SELECT id FROM cleanup_projects);
INSERT INTO cleanup_counts SELECT 0, 'accounts matched', count(*) FROM cleanup_users;
INSERT INTO cleanup_counts SELECT 0, 'of them admins', count(*) FROM cleanup_users WHERE role = 'admin';

WITH d AS (
  DELETE FROM evaluation_runs
  WHERE spec_version_id IN (SELECT id FROM spec_versions WHERE project_id IN (SELECT id FROM cleanup_projects))
     OR repository_id IN (SELECT id FROM repositories WHERE project_id IN (SELECT id FROM cleanup_projects))
  RETURNING 1)
INSERT INTO cleanup_counts SELECT 1, 'evaluation_runs', count(*) FROM d;
WITH d AS (
  DELETE FROM jobs WHERE compilation_id IN (SELECT id FROM compilations WHERE project_id IN (SELECT id FROM cleanup_projects))
  RETURNING 1)
INSERT INTO cleanup_counts SELECT 2, 'jobs', count(*) FROM d;
WITH d AS (
  DELETE FROM artifacts WHERE compilation_id IN (SELECT id FROM compilations WHERE project_id IN (SELECT id FROM cleanup_projects))
  RETURNING 1)
INSERT INTO cleanup_counts SELECT 3, 'artifacts', count(*) FROM d;
WITH d AS (
  DELETE FROM compilation_packages
  WHERE compilation_id IN (SELECT id FROM compilations WHERE project_id IN (SELECT id FROM cleanup_projects))
  RETURNING 1)
INSERT INTO cleanup_counts SELECT 4, 'compilation_packages', count(*) FROM d;
WITH d AS (DELETE FROM compilations WHERE project_id IN (SELECT id FROM cleanup_projects) RETURNING 1)
INSERT INTO cleanup_counts SELECT 5, 'compilations', count(*) FROM d;
WITH d AS (DELETE FROM design_runs WHERE project_id IN (SELECT id FROM cleanup_projects) RETURNING 1)
INSERT INTO cleanup_counts SELECT 6, 'design_runs', count(*) FROM d;
WITH d AS (DELETE FROM spec_versions WHERE project_id IN (SELECT id FROM cleanup_projects) RETURNING 1)
INSERT INTO cleanup_counts SELECT 7, 'spec_versions', count(*) FROM d;
WITH d AS (DELETE FROM repositories WHERE project_id IN (SELECT id FROM cleanup_projects) RETURNING 1)
INSERT INTO cleanup_counts SELECT 8, 'repositories', count(*) FROM d;
WITH d AS (DELETE FROM projects WHERE id IN (SELECT id FROM cleanup_projects) RETURNING 1)
INSERT INTO cleanup_counts SELECT 9, 'projects', count(*) FROM d;
WITH d AS (DELETE FROM ratings WHERE user_id IN (SELECT id FROM cleanup_users) RETURNING 1)
INSERT INTO cleanup_counts SELECT 10, 'ratings', count(*) FROM d;
WITH d AS (DELETE FROM skill_requests WHERE user_id IN (SELECT id FROM cleanup_users) RETURNING 1)
INSERT INTO cleanup_counts SELECT 11, 'skill_requests', count(*) FROM d;
WITH d AS (DELETE FROM oauth_identities WHERE user_id IN (SELECT id FROM cleanup_users) RETURNING 1)
INSERT INTO cleanup_counts SELECT 12, 'oauth_identities', count(*) FROM d;
WITH d AS (DELETE FROM users WHERE id IN (SELECT id FROM cleanup_users) RETURNING 1)
INSERT INTO cleanup_counts SELECT 13, 'users', count(*) FROM d;

\if :apply
  SELECT 'cleanup: APPLY: deleted (committed)';
\else
  SELECT 'cleanup: DRY RUN: would delete (rolled back)';
\endif
SELECT CASE WHEN step = 0 THEN '  ' ELSE '  ' || step || '. ' END || name, n FROM cleanup_counts ORDER BY step, name;

\if :apply
  COMMIT;
\else
  ROLLBACK;
\endif
