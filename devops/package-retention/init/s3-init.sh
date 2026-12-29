#!/bin/sh
# One-shot (compose.package-retention.yaml `package-retention-s3-init`): the package retention job's own S3 identity.
# Runs on every `up` after objectstore-init and is idempotent, as OPS-09's devops/scraping/init/s3-init.sh: it writes
# the policy, deletes the `skillforge-package-retention` user if it exists and creates it again with the key in the
# secret files (a new secret takes effect on the next `up`), attaches the policy, and reads the user back.
#
# The policy:
#   skillforge-packages  list, and delete objects. No get, no put.
#   skillforge-ledger    list, and get objects. No put, no delete: the job reads takedowns and can change nothing
#                        there, whatever its code does (the ledger's own no-delete policy, OPS ledger bucket #120, is
#                        a second lock, for every key).
#   raw, clean           nothing. No bucket creation or deletion, no lifecycle or policy changes.
# test-stack.sh checks each refusal with the key itself. The admin key (S3_ACCESS_KEY in .env) is not touched.
#
# Talks to SeaweedFS's master and filer with `weed shell`, on the default compose network. The key values go to
# `weed shell` on stdin, never on a command line, and are never printed.
set -eu

MASTER="${PACKAGE_RETENTION_WEED_MASTER:-objectstore:9333}"
FILER="${PACKAGE_RETENTION_WEED_FILER:-objectstore:8888}"
USER_NAME=skillforge-package-retention
POLICY_NAME=skillforge-package-retention

read_secret() {
  if [ ! -s "/run/secrets/$1" ]; then
    echo "package-retention-s3-init: the secret $1 is missing or empty (devops/package-retention/package-retention.sh secrets)" >&2
    exit 78
  fi
  value="$(head -n 1 "/run/secrets/$1" | tr -d '\r\n')"
  case "${value}" in
    *[!A-Za-z0-9]*) echo "package-retention-s3-init: $1 must be letters and digits only" >&2; exit 78 ;;
  esac
  printf '%s' "${value}"
}

access_key="$(read_secret package_retention_s3_access_key)"
secret_key="$(read_secret package_retention_s3_secret_key)"

cat > /tmp/package-retention-policy.json <<'JSON'
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow", "Action": ["s3:ListBucket", "s3:GetBucketLocation"],
   "Resource": ["arn:aws:s3:::skillforge-packages", "arn:aws:s3:::skillforge-ledger"]},
  {"Effect": "Allow", "Action": ["s3:DeleteObject"],
   "Resource": ["arn:aws:s3:::skillforge-packages/*"]},
  {"Effect": "Allow", "Action": ["s3:GetObject"],
   "Resource": ["arn:aws:s3:::skillforge-ledger/*"]}
]}
JSON

shell() {
  # SeaweedFS logs (I1208 ...) go to stderr; only the commands' answers are kept.
  weed shell -master="${MASTER}" -filer="${FILER}" 2>/dev/null
}

# `s3.user.delete` of a user that does not exist prints an error and `weed shell` then exits 1 for the whole batch, so
# its exit code is not used: the read-back below is the check.
printf '%s\n' \
  "s3.policy -put -name ${POLICY_NAME} -file /tmp/package-retention-policy.json" \
  "s3.user.delete -name ${USER_NAME}" \
  "s3.user.create -name ${USER_NAME} -access_key ${access_key} -secret_key ${secret_key}" \
  "s3.policy.attach -policy ${POLICY_NAME} -user ${USER_NAME}" | shell > /dev/null || true
unset secret_key

shown="$(printf '%s\n' "s3.user.show -name ${USER_NAME}" | shell)"
case "${shown}" in
  *"\"policies\":[\"${POLICY_NAME}\"]"*"\"access_key\":\"${access_key}\",\"status\":\"Active\""*) ;;
  *)
    echo "package-retention-s3-init: ${USER_NAME} is not as expected after setup (policy ${POLICY_NAME}, one active key)" >&2
    exit 1
    ;;
esac
echo "package-retention-s3-init: ${USER_NAME} is ready (list+delete packages, list+get ledger, nothing else)"
