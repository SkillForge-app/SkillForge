#!/bin/sh
# One-shot (compose.scraping.yaml `scraping-s3-init`): the crawler's own S3 identity in the object store.
# Runs on every `up` after objectstore-init (which makes the buckets) and is idempotent: it writes the policy,
# deletes the `skillforge-crawler` user if it exists and creates it again with the key in the secret files (so a
# new secret takes effect on the next `up`), attaches the policy, and reads the user back.
#
# The policy: list the raw and clean buckets; get, put and delete their objects. Nothing on skillforge-packages,
# no bucket creation or deletion, no lifecycle or policy changes (devops/scraping/README.md has the test).
# The admin key (S3_ACCESS_KEY in .env) is not touched.
#
# Talks to SeaweedFS's master and filer with `weed shell`, on the default compose network. The crawler itself
# never reaches those ports: it is not on a network with `objectstore` (devops/scraping/proxy/relay.py).
# The key values go to `weed shell` on stdin, never on a command line, and are never printed.
set -eu

MASTER="${SCRAPING_WEED_MASTER:-objectstore:9333}"
FILER="${SCRAPING_WEED_FILER:-objectstore:8888}"
USER_NAME=skillforge-crawler
POLICY_NAME=skillforge-crawler

read_secret() {
  if [ ! -s "/run/secrets/$1" ]; then
    echo "scraping-s3-init: the secret $1 is missing or empty (devops/scraping/scraping.sh secrets)" >&2
    exit 78
  fi
  value="$(head -n 1 "/run/secrets/$1" | tr -d '\r\n')"
  case "${value}" in
    *[!A-Za-z0-9]*) echo "scraping-s3-init: $1 must be letters and digits only" >&2; exit 78 ;;
  esac
  printf '%s' "${value}"
}

access_key="$(read_secret scraping_s3_access_key)"
secret_key="$(read_secret scraping_s3_secret_key)"

cat > /tmp/crawler-policy.json <<'JSON'
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:GetBucketLocation"],
   "Resource": ["arn:aws:s3:::skillforge-raw", "arn:aws:s3:::skillforge-clean"]},
  {"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
   "Resource": ["arn:aws:s3:::skillforge-raw/*", "arn:aws:s3:::skillforge-clean/*"]}
]}
JSON

shell() {
  # SeaweedFS logs (I1208 ...) go to stderr; only the commands' answers are kept.
  weed shell -master="${MASTER}" -filer="${FILER}" 2>/dev/null
}

# `s3.user.delete` of a user that does not exist prints an error and changes nothing, and `weed shell` then exits
# 1 for the whole batch. So its exit code is not used: the read-back below is the check.
printf '%s\n' \
  "s3.policy -put -name ${POLICY_NAME} -file /tmp/crawler-policy.json" \
  "s3.user.delete -name ${USER_NAME}" \
  "s3.user.create -name ${USER_NAME} -access_key ${access_key} -secret_key ${secret_key}" \
  "s3.policy.attach -policy ${POLICY_NAME} -user ${USER_NAME}" | shell > /dev/null || true
unset secret_key

shown="$(printf '%s\n' "s3.user.show -name ${USER_NAME}" | shell)"
case "${shown}" in
  *"\"policies\":[\"${POLICY_NAME}\"]"*"\"access_key\":\"${access_key}\",\"status\":\"Active\""*) ;;
  *)
    echo "scraping-s3-init: ${USER_NAME} is not as expected after setup (policy ${POLICY_NAME}, one active key)" >&2
    exit 1
    ;;
esac
echo "scraping-s3-init: ${USER_NAME} is ready (policy ${POLICY_NAME}: raw and clean buckets only)"
