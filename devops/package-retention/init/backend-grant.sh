#!/bin/sh
# One-shot (compose.package-retention.yaml `package-retention-backend-grant`): Backend's own grant for the package
# retention job, so nobody runs it by hand. Runs on every `up`, AFTER package-retention-db-init has created the role
# skillforge_package_retention (Backend's SQL names it), as the database owner (PGPASSWORD from .env, as `migrate` does).
#
# It runs Backend's backend/scripts/retention_permissions.sql (#146) exactly as Backend wrote it: this file adds no
# right of its own. That SQL is one transaction and idempotent (CREATE ROLE only if missing, GRANT/REVOKE/ALTER OWNER
# give the same result every time), so running it on every `up` changes nothing after the first. The file comes from
# Backend's source, the same one migrate is built from (SKILLFORGE_BACKEND_SRC, mounted read-only at /backend-src), so
# the grant always matches the migrations that made the function.
#
# Exit 0 with one `skipped` line, nothing changed: report_package_deletion is not installed (a Backend without #146),
#   like the job, which skips then too.
# Exit 0, `granted`: the SQL ran, and the role can execute the function.
# Exit 1: the function is there but the role or Backend's file is missing, the SQL failed (its transaction is rolled
#   back), or the role still cannot execute the function afterwards. The schedule does not start.
set -eu

sql=/backend-src/scripts/retention_permissions.sql
fn='public.report_package_deletion(uuid, uuid, text)'
role=skillforge_package_retention
say() { echo "package-retention-backend-grant: $*"; }

state="$(psql -v ON_ERROR_STOP=1 --no-psqlrc --quiet --tuples-only --no-align -c "
SELECT CASE WHEN to_regprocedure('${fn}') IS NULL THEN 'missing'
            WHEN to_regrole('${role}') IS NULL THEN 'no_role'
            ELSE 'ok' END")"
case "${state}" in
  missing)
    say "skipped: report_package_deletion is not installed (a Backend without #146); nothing granted"
    exit 0
    ;;
  no_role)
    say "${role} does not exist: package-retention-db-init must run first" >&2
    exit 1
    ;;
  ok) ;;
  *)
    say "unexpected answer from the database: ${state}" >&2
    exit 1
    ;;
esac
if [ ! -s "${sql}" ]; then
  say "report_package_deletion is installed but Backend's backend/scripts/retention_permissions.sql is not in" \
    "SKILLFORGE_BACKEND_SRC (mounted at /backend-src): point it at the Backend source migrate is built from" >&2
  exit 1
fi

psql -v ON_ERROR_STOP=1 --no-psqlrc --quiet -f "${sql}"

can="$(psql -v ON_ERROR_STOP=1 --no-psqlrc --quiet --tuples-only --no-align -c \
  "SELECT has_function_privilege('${role}', to_regprocedure('${fn}'), 'EXECUTE')")"
if [ "${can}" != t ]; then
  say "Backend's retention_permissions.sql ran, but ${role} still cannot execute report_package_deletion" >&2
  exit 1
fi
say "granted: Backend's retention_permissions.sql ran; ${role} can execute report_package_deletion"
