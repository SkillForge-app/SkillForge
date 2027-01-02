#!/usr/bin/env bash
# Staging's secrets in SSM Parameter Store (OPS-04, devops/aws/README.md, "Secrets"). Run it in AWS CloudShell.
# Every secret is a SecureString parameter (AWS's aws/ssm key, standard tier: free) made here, never in git and never
# in Terraform's state. No value is ever printed.
#
#   bash devops/aws/secrets.sh                  create every generated secret that is missing (openssl rand)
#   bash devops/aws/secrets.sh --set NAME       type or paste one value at a hidden prompt (create or replace)
#   bash devops/aws/secrets.sh --list           names and last-changed dates of every staging parameter
#
# Generated (production.env.example leaves them empty): POSTGRES_PASSWORD, JWT_SECRET_KEY, SESSION_SECRET_KEY,
# AI_READER_PASSWORD, S3_ACCESS_KEY, S3_SECRET_KEY, S3_LEDGER_ACCESS_KEY, S3_LEDGER_SECRET_KEY. Each one is
# generated on its own, so JWT_SECRET_KEY and SESSION_SECRET_KEY differ, as Backend requires. Also
# CRAWLER_DB_PASSWORD, skillforge_crawler's (hex: db-init.sh takes letters and digits only), which only the kb-ingest
# workflow reads: the role gets it when kb-ingest crawler-role runs with apply (README.md, "Knowledge-base ingest").
# Typed with --set: TUNNEL_TOKEN (Cloudflare's tunnel token; it is cloudflared's, not production.env's) and
# OPENROUTER_API_KEY, which `llm-mode.sh real` asks for when it is missing (only a real-mode deploy puts it on the host).
#
# A changed value reaches the stack at the next deploy (production.env is written again each time), except
# POSTGRES_PASSWORD and AI_READER_PASSWORD, which PostgreSQL keeps in its volume: change those in the database too
# (README.md, "Rotating a secret").
set -euo pipefail

REGION=eu-north-1
ENV_PATH=/skillforge/staging/env
TUNNEL_PARAM=/skillforge/staging/cloudflared/TUNNEL_TOKEN
GENERATED=(POSTGRES_PASSWORD JWT_SECRET_KEY SESSION_SECRET_KEY AI_READER_PASSWORD S3_ACCESS_KEY S3_SECRET_KEY
  S3_LEDGER_ACCESS_KEY S3_LEDGER_SECRET_KEY CRAWLER_DB_PASSWORD)

say() { printf 'secrets: %s\n' "$*"; }
die() { printf 'secrets: ERROR: %s\n' "$*" >&2; exit 1; }

command -v aws > /dev/null || die "no aws CLI: run this in AWS CloudShell"
command -v openssl > /dev/null || die "no openssl"
export AWS_REGION="${REGION}" AWS_DEFAULT_REGION="${REGION}" AWS_PAGER=""

WORK="$(mktemp -d)"
chmod 700 "${WORK}"
trap 'rm -rf "${WORK}"' EXIT

param_name() {
  case "$1" in
    TUNNEL_TOKEN) echo "${TUNNEL_PARAM}" ;;
    *) echo "${ENV_PATH}/$1" ;;
  esac
}
exists() { aws ssm get-parameter --name "$1" --query Parameter.Name --output text > /dev/null 2>&1; }

# put <parameter> <file with the value>: the value goes to the CLI as file://, never on a command line.
put() {
  aws ssm put-parameter --name "$1" --type SecureString --tier Standard --overwrite \
    --description "SkillForge staging secret (devops/aws/secrets.sh)" --value "file://$2" > /dev/null
}

generate() {
  case "$1" in
    S3_ACCESS_KEY | S3_LEDGER_ACCESS_KEY) openssl rand -hex 16 ;;
    *) openssl rand -hex 32 ;;
  esac
}

case "${1:-}" in
  "")
    made=0
    for name in "${GENERATED[@]}"; do
      param="$(param_name "${name}")"
      if exists "${param}"; then
        say "${param}: exists, kept"
        continue
      fi
      (umask 077 && generate "${name}" | tr -d '\n' > "${WORK}/value")
      put "${param}" "${WORK}/value"
      rm -f "${WORK}/value"
      say "${param}: created"
      made=$((made + 1))
    done
    say "${made} created. Still to type: --set TUNNEL_TOKEN$(exists "${TUNNEL_PARAM}" && echo ' (exists)')"
    ;;
  --set)
    name="${2:-}"
    [[ "${name}" =~ ^[A-Z][A-Z0-9_]*$ ]] || die "usage: secrets.sh --set NAME (TUNNEL_TOKEN, OPENROUTER_API_KEY, ...)"
    param="$(param_name "${name}")"
    case "${name}" in
      POSTGRES_PASSWORD | AI_READER_PASSWORD | CRAWLER_DB_PASSWORD)
        exists "${param}" && say "WARNING: PostgreSQL keeps ${name} in its volume: change it there too (README.md, Rotating a secret)"
        ;;
    esac
    [ -t 0 ] || die "--set reads the value at a hidden prompt: run it in a terminal"
    IFS= read -r -s -p "Value for ${param} (hidden): " value
    echo
    [ -n "${value}" ] || die "empty value: nothing changed"
    [[ "${value}" != *"'"* ]] || die "single quotes are not allowed (production.env quotes with them)"
    (umask 077 && printf '%s' "${value}" > "${WORK}/value")
    unset value
    put "${param}" "${WORK}/value"
    say "${param}: set"
    ;;
  --list)
    aws ssm get-parameters-by-path --path /skillforge/staging --recursive \
      --query 'Parameters[].[Name,Type,LastModifiedDate]' --output table
    ;;
  *)
    die "usage: secrets.sh [--set NAME | --list]"
    ;;
esac
