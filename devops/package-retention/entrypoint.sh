#!/bin/sh
# The package retention image's entrypoint: builds the job's connection settings from its compose secrets, then runs
# the command. Used by `package-retention` and `package-retention-schedule` (compose.package-retention.yaml).
#
#   /run/secrets/package_retention_db_password    the skillforge_package_retention role's password -> DATABASE_URL
#   /run/secrets/package_retention_s3_access_key  the job's own S3 key (list packages and ledger, get ledger, delete
#   /run/secrets/package_retention_s3_secret_key  packages; init/s3-init.sh)                 -> S3_ACCESS_KEY/SECRET
#
# File secrets, not `environment:` (which `docker inspect` shows), as OPS-09's crawler. Nothing is printed.
# DATABASE_URL's host, port and database come from PACKAGE_RETENTION_DB_HOST/PORT/NAME (compose sets them).
set -eu

read_secret() {
  if [ ! -s "/run/secrets/$1" ]; then
    echo "package-retention: the secret $1 is missing or empty (devops/package-retention/package-retention.sh secrets)" >&2
    exit 78
  fi
  value="$(head -n 1 "/run/secrets/$1" | tr -d '\r\n')"
  case "${value}" in
    # Letters and digits only, so the password can go in a URL as it is.
    *[!A-Za-z0-9]*) echo "package-retention: $1 must be letters and digits only" >&2; exit 78 ;;
  esac
  printf '%s' "${value}"
}

db_password="$(read_secret package_retention_db_password)"
DATABASE_URL="postgresql://skillforge_package_retention:${db_password}@${PACKAGE_RETENTION_DB_HOST:-postgres}:${PACKAGE_RETENTION_DB_PORT:-5432}/${PACKAGE_RETENTION_DB_NAME:-skillforge}"
unset db_password
S3_ACCESS_KEY="$(read_secret package_retention_s3_access_key)"
S3_SECRET_KEY="$(read_secret package_retention_s3_secret_key)"
export DATABASE_URL S3_ACCESS_KEY S3_SECRET_KEY

exec "$@"
