#!/usr/bin/env bash
# Switch staging's LLM between fake and real, in one command (devops/aws/README.md, "LLM mode"). Run it in AWS
# CloudShell, from the repository: it uses the same AWS rights as secrets.sh and terraform.
#
#   bash devops/aws/llm-mode.sh                  print the mode, and whether the OpenRouter key is stored
#   bash devops/aws/llm-mode.sh real             real model calls (OpenRouter), for a planned session only
#   bash devops/aws/llm-mode.sh real --new-key   the same, and type a new key first
#   bash devops/aws/llm-mode.sh fake             back to the canned pipeline: no model calls
#
# fake = SKILLFORGE_PIPELINE=fake + SKILLFORGE_LLM_BACKEND=fake; real = real + litellm. A switch:
#   1. real only: asks you to confirm the key has a credit limit in OpenRouter, then, if the key is not stored yet
#      (or with --new-key), runs `secrets.sh --set OPENROUTER_API_KEY`: a hidden prompt, a SecureString parameter,
#      never printed, never in git or in Terraform's state;
#   2. sets the two parameters under /skillforge/staging/env (Terraform created them and ignores their values);
#   3. redeploys the tag that runs now, so production.env is written again: the deploy document's `status` names the
#      tag, then the same document deploys that tag. It is the document the deploy-staging workflow runs; the tag's
#      images are already in ECR, so nothing is built. Not run when nothing is deployed yet.
# fake changes those two parameters and nothing else: the key stays in Parameter Store. A deploy in fake mode leaves
# it out of the host's production.env, so only a real-mode deploy puts it on the host, and only the api and the worker
# get it (both call models).
#
# Exit: 0 switched (or printed); 1 refused or failed (the output says what changed); 2 or 3 the redeploy was not
# healthy (deploy.sh's codes: 2 rolled back to the previous tag, 3 a person must look).
set -euo pipefail

REGION=eu-north-1
ENV_PATH=/skillforge/staging/env
KEY_PARAM="${ENV_PATH}/OPENROUTER_API_KEY"
DOCUMENT=skillforge-staging-deploy
# The same text as local.llm_mode_description in terraform/ssm.tf, so a switch shows no drift in a plan.
DESCRIPTION="LLM mode: devops/aws/llm-mode.sh switches it (Terraform only creates it)"
TAG_RE='^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-rc\.[1-9][0-9]*)?$'
HERE="$(cd "$(dirname "$0")" && pwd)"

say() { printf 'llm-mode: %s\n' "$*"; }
die() { printf 'llm-mode: ERROR: %s\n' "$*" >&2; exit 1; }
usage() { die "usage: llm-mode.sh [real [--new-key] | fake]"; }

command -v aws > /dev/null || die "no aws CLI: run this in AWS CloudShell"
export AWS_REGION="${REGION}" AWS_DEFAULT_REGION="${REGION}" AWS_PAGER=""

param() { aws ssm get-parameter --name "${ENV_PATH}/$1" --query Parameter.Value --output text 2> /dev/null || echo missing; }

# The key: whether it is stored, and when it changed. Its value is never read.
key_state() {
  local changed
  if changed="$(aws ssm get-parameter --name "${KEY_PARAM}" --query Parameter.LastModifiedDate --output text 2> /dev/null)"; then
    echo "stored (changed ${changed})"
  else
    echo "not stored"
  fi
}

show_mode() {
  local pipeline backend mode
  pipeline="$(param SKILLFORGE_PIPELINE)"
  backend="$(param SKILLFORGE_LLM_BACKEND)"
  case "${pipeline}:${backend}" in
    fake:fake) mode=fake ;;
    real:litellm) mode=real ;;
    *) mode="neither fake nor real" ;;
  esac
  say "mode: ${mode} (SKILLFORGE_PIPELINE=${pipeline}, SKILLFORGE_LLM_BACKEND=${backend}, in Parameter Store)"
  say "OpenRouter key: $(key_state)"
}

set_param() {
  aws ssm put-parameter --name "${ENV_PATH}/$1" --type String --tier Standard --overwrite \
    --description "${DESCRIPTION}" --value "$2" > /dev/null
}

# run_document <instance> <action>: the deploy document; its output goes to ${OUTPUT}; returns its exit code.
# Called in `|| rc=$?`, where set -e is off: every failure here is checked by hand.
run_document() {
  local instance="$1" action="$2" command_id status code
  if ! command_id="$(aws ssm send-command --instance-ids "${instance}" --document-name "${DOCUMENT}" \
    --parameters "action=${action}" --timeout-seconds 600 --comment "llm-mode.sh: ${action}" \
    --query Command.CommandId --output text 2> "${OUTPUT}")" || [ -z "${command_id}" ]; then
    echo "aws ssm send-command failed (above): nothing ran on the host" >> "${OUTPUT}"
    return 1
  fi
  status=Pending
  for _ in $(seq 1 420); do
    sleep 10
    status="$(aws ssm get-command-invocation --command-id "${command_id}" --instance-id "${instance}" \
      --query Status --output text 2> /dev/null || echo Pending)"
    case "${status}" in Pending | InProgress | Delayed) continue ;; *) break ;; esac
  done
  aws ssm get-command-invocation --command-id "${command_id}" --instance-id "${instance}" \
    --query '[StandardOutputContent, StandardErrorContent]' --output text > "${OUTPUT}" 2>&1 || true
  code="$(aws ssm get-command-invocation --command-id "${command_id}" --instance-id "${instance}" \
    --query ResponseCode --output text 2> /dev/null || echo -1)"
  case "${status}" in
    Success | Failed) ;;
    *) printf 'the SSM command %s ended %s (is the SSM agent online? Fleet Manager)\n' "${command_id}" "${status}" >> "${OUTPUT}" ;;
  esac
  [[ "${code}" =~ ^[0-9]+$ ]] || code=1
  return "${code}"
}

redeploy() {
  local instance tag rc=0
  local -a ids
  mapfile -t ids < <(aws ec2 describe-instances \
    --filters Name=tag:skillforge-deploy,Values=staging Name=instance-state-name,Values=running \
    --query 'Reservations[].Instances[].InstanceId' --output text | tr '\t' '\n' | sed '/^$/d')
  if [ "${#ids[@]}" != 1 ]; then
    say "found ${#ids[@]} running instances tagged skillforge-deploy=staging, not 1: nothing redeployed."
    say "The mode applies at the next deploy (start the instance, then run this again)."
    return 1
  fi
  instance="${ids[0]}"
  say "asking ${instance} what runs now (deploy document, status)"
  if ! run_document "${instance}" status; then
    if grep -q 'nothing has been deployed here yet' "${OUTPUT}"; then
      say "nothing is deployed yet: the first deploy will use this mode"
      return 0
    fi
    cat "${OUTPUT}"
    say "status failed (above): nothing redeployed"
    return 1
  fi
  tag="$(sed -n 's/^current:[[:space:]]*//p' "${OUTPUT}" | head -1 | tr -d '\r')"
  if [ -z "${tag}" ] || [ "${tag}" = none ]; then
    say "nothing is deployed yet: the first deploy will use this mode"
    return 0
  fi
  [[ "${tag}" =~ ${TAG_RE} ]] || { cat "${OUTPUT}"; die "status names '${tag}', which is not a release tag: nothing redeployed"; }
  say "redeploying ${tag} so production.env is written again (a few minutes)"
  run_document "${instance}" "${tag}" || rc=$?
  cat "${OUTPUT}"
  case "${rc}" in
    0) say "${tag} redeployed and healthy" ;;
    2) say "${tag} was not healthy with the new settings; deploy.sh rolled back to the PREVIOUS tag, which is healthy (deploy-staging status shows it)" ;;
    3) say "${tag} is not healthy, and neither is the rollback: a person must look (Session Manager, deploy.sh status)" ;;
    *) say "the redeploy was refused or failed before the running stack changed (exit ${rc}): the output above says why" ;;
  esac
  return "${rc}"
}

target="${1:-}"
new_key=no
case "${target}" in
  "")
    [ $# = 0 ] || usage
    show_mode
    exit 0
    ;;
  real)
    [ $# -le 2 ] || usage
    case "${2:-}" in "") ;; --new-key) new_key=yes ;; *) usage ;; esac
    ;;
  fake) [ $# = 1 ] || usage ;;
  *) usage ;;
esac

OUTPUT="$(mktemp)"
trap 'rm -f "${OUTPUT}"' EXIT
show_mode

if [ "${target}" = real ]; then
  [ -t 0 ] || die "'real' asks two questions: run it in a terminal"
  cat << 'EOF'

  Real mode makes real OpenRouter calls, paid with the key's credit. Staging is PUBLIC in sslip mode: anyone who
  finds the URL can sign up, and every new account gets its own spending allowance. Use real mode only for the
  planned session (the discussion, the supervisor's trial) and switch back with `llm-mode.sh fake` right after.

EOF
  read -r -p "Does this OpenRouter key have a credit limit set in OpenRouter (Settings > API Keys > the key)? Type yes: " answer
  [ "${answer}" = yes ] || die "set a credit limit on the key first (README.md, LLM mode): nothing changed"
  if [ "${new_key}" = yes ] || ! aws ssm get-parameter --name "${KEY_PARAM}" --query Parameter.Name --output text > /dev/null 2>&1; then
    say "the key goes to Parameter Store as a SecureString (hidden prompt, never printed)"
    bash "${HERE}/secrets.sh" --set OPENROUTER_API_KEY
  fi
  aws ssm get-parameter --name "${KEY_PARAM}" --query Parameter.Name --output text > /dev/null 2>&1 \
    || die "no ${KEY_PARAM}: nothing changed"
  set_param SKILLFORGE_PIPELINE real
  set_param SKILLFORGE_LLM_BACKEND litellm
else
  set_param SKILLFORGE_PIPELINE fake
  set_param SKILLFORGE_LLM_BACKEND fake
fi
say "Parameter Store: ${target}. The host takes it at the redeploy."

rc=0
redeploy || rc=$?
show_mode
if [ "${rc}" != 0 ]; then
  say "Parameter Store says ${target}, but the host may still run the mode it had: fix the cause and run this again"
fi
exit "${rc}"
