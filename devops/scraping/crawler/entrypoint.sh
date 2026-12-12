#!/bin/sh
# The crawler image's entrypoint (OPS-09): builds the crawler's connection settings from its compose secrets,
# then runs the command. Used by `crawler`, `crawler-schedule` and `remove-url` (compose.scraping.yaml).
#
#   /run/secrets/scraping_db_password    the skillforge_crawler role's password -> DATABASE_URL
#   /run/secrets/scraping_s3_access_key  the crawler's own S3 key (raw and clean buckets only) -> S3_ACCESS_KEY
#   /run/secrets/scraping_s3_secret_key                                                     -> S3_SECRET_KEY
#
# File secrets, not `environment:`: an environment variable is part of the container's configuration, which
# `docker inspect` shows. These values exist only in the files (read-only bind mounts) and in the environment of
# the process this script starts. Nothing is printed: no `set -x`, no echo of a value.
# DATABASE_URL's host, port and database come from SCRAPING_DB_HOST/PORT/NAME (compose sets them).
set -eu

read_secret() {
  if [ ! -s "/run/secrets/$1" ]; then
    echo "crawler: the secret $1 is missing or empty (devops/scraping/scraping.sh secrets makes it)" >&2
    exit 78
  fi
  # The first line, without a trailing newline or carriage return.
  head -n 1 "/run/secrets/$1" | tr -d '\r\n'
}

db_password="$(read_secret scraping_db_password)"
case "${db_password}" in
  *[!A-Za-z0-9]*)
    # Letters and digits only, so it can go in a URL as it is (scraping.sh secrets makes 48 hex characters).
    echo "crawler: scraping_db_password must be letters and digits only" >&2
    exit 78
    ;;
esac
DATABASE_URL="postgresql://skillforge_crawler:${db_password}@${SCRAPING_DB_HOST:-postgres}:${SCRAPING_DB_PORT:-5432}/${SCRAPING_DB_NAME:-skillforge}"
export DATABASE_URL
unset db_password
# remove-url needs the database only, so compose gives it no S3 key and sets SCRAPING_S3=none. Anything else
# needs both S3 secrets, and a missing one stops it here rather than at the first upload.
case "${SCRAPING_S3:-required}" in
  required)
    S3_ACCESS_KEY="$(read_secret scraping_s3_access_key)"
    S3_SECRET_KEY="$(read_secret scraping_s3_secret_key)"
    export S3_ACCESS_KEY S3_SECRET_KEY
    ;;
  none) ;;
  *) echo "crawler: SCRAPING_S3 must be required or none" >&2; exit 78 ;;
esac

exec "$@"
