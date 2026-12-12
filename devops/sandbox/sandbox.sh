#!/usr/bin/env bash
# The evaluation sandbox (OPS-14): build it, prove its isolation, run the AI-16 harness in it.
# devops/sandbox/README.md explains each step. Works the same on a laptop (Docker Desktop, Git Bash),
# in a codespace and on a GitHub runner: it needs bash, git, docker compose and python3 (or python).
#
#   bash devops/sandbox/sandbox.sh build [--agents]  export the pinned ai/, build the images
#   bash devops/sandbox/sandbox.sh check             isolation checks, inside and out   -> out/check/
#   bash devops/sandbox/sandbox.sh fake              the harness on the seed benchmark, fake mode -> out/fake/
#   bash devops/sandbox/sandbox.sh agents            claude/codex versions and recipe flags (no model call)
#   bash devops/sandbox/sandbox.sh live --skill NAME --instructions FILE [--limit N] [--yes]
#                                                    a live AI-16 run: prints the plan; runs only with --yes
#   bash devops/sandbox/sandbox.sh down              remove the sandbox's containers and networks
#
# Settings (environment): SANDBOX_CPUS (2), SANDBOX_MEMORY_BYTES (2 GiB), SANDBOX_PIDS (256),
# SANDBOX_WORK_BYTES (512 MiB), SANDBOX_PROJECT (skillforge-sandbox), SANDBOX_TAG (local),
# SANDBOX_OUT (devops/sandbox/out). SANDBOX_AI_SRC: an ai/ folder to build instead of the pinned export
# (development only; the image then records "unpinned").
#
# Keys: only `live --yes` writes one, from OPENROUTER_API_KEY in this shell, into the openrouter key
# file (devops/sandbox/.secrets/, folder 0700), and empties it again on exit. Nothing prints a key.
set -euo pipefail

# Git Bash (Windows) rewrites /path arguments for docker.exe, which breaks paths inside the container
# (/opt/sandbox/...). Turn that off, and give docker the host paths in C:/ form (pwd -W) instead.
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && { pwd -W 2> /dev/null || pwd; })"
ROOT="$(git -C "${HERE}" rev-parse --show-toplevel)"
COMPOSE_FILE="${HERE}/compose.sandbox.yaml"
export SANDBOX_PROJECT="${SANDBOX_PROJECT:-skillforge-sandbox}"
export SANDBOX_CPUS="${SANDBOX_CPUS:-2}"
export SANDBOX_MEMORY_BYTES="${SANDBOX_MEMORY_BYTES:-2147483648}"
export SANDBOX_PIDS="${SANDBOX_PIDS:-256}"
export SANDBOX_WORK_BYTES="${SANDBOX_WORK_BYTES:-536870912}"
export SANDBOX_TAG="${SANDBOX_TAG:-local}"
OUT="${SANDBOX_OUT:-${HERE}/out}"
SECRETS="${HERE}/.secrets"
EXPORT="${HERE}/.build/ai"
RELEASE=/app/ai/evaluation/benchmarks/seed/releases/1.0.0

log() { printf 'sandbox: %s\n' "$*" >&2; }
die() { printf 'sandbox: ERROR: %s\n' "$*" >&2; exit 1; }
compose() { docker compose -f "${COMPOSE_FILE}" "$@"; }

python_bin() {
  if python3 -c '' > /dev/null 2>&1; then echo python3; else echo python; fi
}

# ------------------------------------------------------------------ the pinned ai/

pinned_ref() {
  local found
  found="$(grep -E '^SANDBOX_AI_REF=' "${HERE}/sources.env" | tr -d '\r' || true)"
  [ "$(printf '%s\n' "${found}" | grep -c .)" = 1 ] || die "sources.env needs exactly one SANDBOX_AI_REF= line"
  found="${found#*=}"
  [[ "${found}" =~ ^[0-9a-f]{40}$ ]] || die "SANDBOX_AI_REF must be a full 40-character commit SHA, not '${found}'"
  printf '%s\n' "${found}"
}

# Exports ai/ at the pinned commit into .build/ai/ with `git archive` (the working tree and index are
# never touched). A SHA already in the repository needs no network; a shallow CI checkout fetches it.
export_ai() {
  if [ -n "${SANDBOX_AI_SRC:-}" ]; then
    [ -f "${SANDBOX_AI_SRC}/evaluation/harness/__main__.py" ] || die "SANDBOX_AI_SRC has no evaluation/harness/"
    export SANDBOX_AI_REF=unpinned
    log "ai/: ${SANDBOX_AI_SRC} (SANDBOX_AI_SRC, not the pin)"
    return
  fi
  local ref previous=""
  ref="$(pinned_ref)"
  export SANDBOX_AI_REF="${ref}"
  [ -f "${EXPORT}.ref" ] && previous="$(cat "${EXPORT}.ref")"
  if [ "${previous}" = "${ref}" ] && [ -f "${EXPORT}/evaluation/harness/__main__.py" ]; then
    log "ai/: ${ref:0:12} (already exported)"
    return
  fi
  if ! git -C "${ROOT}" cat-file -e "${ref}^{commit}" 2> /dev/null; then
    local depth=()
    [ "$(git -C "${ROOT}" rev-parse --is-shallow-repository)" = true ] && depth=(--depth=1)
    git -C "${ROOT}" fetch --quiet --no-tags "${depth[@]}" origin "${ref}" || die "cannot fetch ${ref} from origin"
  fi
  git -C "${ROOT}" cat-file -e "${ref}:ai/evaluation/harness/__main__.py" 2> /dev/null \
    || die "${ref:0:12} has no ai/evaluation/harness/"
  rm -rf "${HERE}/.build"
  mkdir -p "${HERE}/.build"
  git -C "${ROOT}" archive --format=tar "${ref}" ai | tar -x -C "${HERE}/.build"
  printf '%s\n' "${ref}" > "${EXPORT}.ref"
  log "ai/: ${ref:0:12} -> devops/sandbox/.build/ai/"
}

# ------------------------------------------------------------------ key files

# Compose needs the three files to exist. Empty: no key. The folder is the user's alone (0700); the
# files are 0644 so the container's own user can read them on a Linux host.
reset_keys() {
  mkdir -p "${SECRETS}"
  chmod 700 "${SECRETS}"
  local name
  for name in openrouter anthropic openai; do
    : > "${SECRETS}/${name}_api_key"
    chmod 644 "${SECRETS}/${name}_api_key"
  done
}

cleanup() {
  local code=$?
  compose down --remove-orphans --timeout 5 > /dev/null 2>&1 || true
  [ -d "${SECRETS}" ] && reset_keys
  exit "${code}"
}

# ------------------------------------------------------------------ commands

cmd_build() {
  if [ "${1:-}" = "--agents" ]; then
    export SANDBOX_TARGET=sandbox-agents SANDBOX_IMAGE=skillforge-sandbox-agents
  fi
  export_ai
  reset_keys
  compose build egress-proxy sandbox
  log "built: $(docker image inspect --format '{{index .Config.Labels "org.skillforge.sandbox.ai-ref"}}' \
    "${SANDBOX_IMAGE:-skillforge-sandbox}:${SANDBOX_TAG}") (ai/ commit recorded in the image)"
}

cmd_check() {
  local dir="${OUT}/check" name="${SANDBOX_PROJECT}-check" code=0 py probe
  py="$(python_bin)"
  export_ai
  rm -rf "${dir}"
  mkdir -p "${dir}"
  trap cleanup EXIT
  reset_keys
  # A made-up key, only for this check: it must reach the box (as OPENROUTER_API_KEY, length only
  # printed) and appear nowhere outside it.
  "${py}" -c "import secrets; print('sandbox-canary-' + secrets.token_hex(16))" > "${dir}/canary"
  cp "${dir}/canary" "${SECRETS}/openrouter_api_key"
  export SANDBOX_KEYS=openrouter
  compose up --detach --wait --wait-timeout 60 egress-proxy
  compose run --detach --name "${name}" sandbox sleep 900 > /dev/null
  # Where the host is, or would be, on the box's network: found after the box has its address.
  probe="$("${py}" "${HERE}/checks/inspect_check.py" --host-probe-for "${name}")" \
    || die "cannot work out the host probe address"
  log "inside the box: isolation_check.py (host probe address ${probe})"
  docker exec "${name}" /opt/sandbox/entrypoint.sh python /opt/sandbox/isolation_check.py \
    --cpus "${SANDBOX_CPUS}" --memory "${SANDBOX_MEMORY_BYTES}" --pids "${SANDBOX_PIDS}" \
    --work-bytes "${SANDBOX_WORK_BYTES}" --host-probe "${probe}" \
    --json /work/isolation.json > "${dir}/inside.txt" 2>&1 || code=1
  cat "${dir}/inside.txt"
  docker exec "${name}" cat /work/isolation.json > "${dir}/inside.json" || code=1
  compose logs --no-color egress-proxy > "${dir}/proxy.log" 2>&1
  docker logs "${name}" > "${dir}/sandbox.log" 2>&1
  log "from the host: inspect_check.py"
  "${py}" "${HERE}/checks/inspect_check.py" --container "${name}" \
    --proxy "$(compose ps --quiet egress-proxy)" \
    --cpus "${SANDBOX_CPUS}" --memory "${SANDBOX_MEMORY_BYTES}" --pids "${SANDBOX_PIDS}" \
    --canary-file "${dir}/canary" --log "${dir}/proxy.log" --log "${dir}/sandbox.log" \
    --log "${dir}/inside.txt" --log "${dir}/inside.json" \
    --json "${dir}/outside.json" | tee "${dir}/outside.txt" || code=1
  rm -f "${dir}/canary"
  if [ "${code}" = 0 ]; then log "isolation: every check passed (${dir})"; else log "isolation: FAILED (${dir})"; fi
  return "${code}"
}

cmd_fake() {
  local dir="${OUT}/fake" code=0
  export_ai
  rm -rf "${dir}"
  mkdir -p "${dir}"
  trap cleanup EXIT
  reset_keys
  export SANDBOX_KEYS="" SANDBOX_LLM_BACKEND=fake
  compose up --detach --wait --wait-timeout 60 egress-proxy
  log "the AI-16 harness, fake mode, every skill of the seed release (reports come out on stdout as tar)"
  compose run --rm -T sandbox python /opt/sandbox/fake_harness.py --tar \
    > "${dir}/out.tar" 2> "${dir}/run.log" || code=1
  cat "${dir}/run.log" >&2
  tar -x -C "${dir}" < "${dir}/out.tar" && rm "${dir}/out.tar"
  compose logs --no-color egress-proxy > "${dir}/proxy.log" 2>&1
  # Fake mode makes no network call at all: the proxy must have seen no connection from the box
  # (its own healthcheck comes from 127.0.0.1 and is not counted).
  local connections
  connections="$(grep '"decision": "\(allow\|deny\|error\)"' "${dir}/proxy.log"     | grep -c -v '"client": "127.0.0.1"' || true)"
  if [ "${connections}" != 0 ]; then
    log "the proxy saw ${connections} connection attempt(s) during a fake run"
    code=1
  else
    log "proxy: 0 connection attempts during the fake run"
  fi
  docker image inspect --format '{{index .Config.Labels "org.skillforge.sandbox.ai-ref"}}' \
    "${SANDBOX_IMAGE:-skillforge-sandbox}:${SANDBOX_TAG}" > "${dir}/ai-ref"
  if [ "${code}" = 0 ]; then log "fake run: passed (${dir})"; else log "fake run: FAILED (${dir})"; fi
  return "${code}"
}

cmd_agents() {
  export SANDBOX_TARGET=sandbox-agents SANDBOX_IMAGE=skillforge-sandbox-agents SANDBOX_KEYS=""
  local dir="${OUT}/agents"
  rm -rf "${dir}"
  mkdir -p "${dir}"
  trap cleanup EXIT
  reset_keys
  compose up --detach --wait --wait-timeout 60 egress-proxy
  # No model call. The versions must print. Whether --help lists each flag that
  # ai/docs/ai/execution-recipes.md uses is reported, not enforced: a CLI can accept a flag its help
  # hides, and only a real run settles it (the recipes' "unverified" list).
  # shellcheck disable=SC2016  # expanded by the shell inside the box, not here
  compose run --rm -T sandbox sh -eu -c '
    echo "claude --version: $(claude --version)"
    echo "codex --version: $(codex --version)"
    claude --help > "${TMPDIR}/claude-help"
    codex exec --help > "${TMPDIR}/codex-help"
    for flag in --print --output-format --verbose --model --max-turns --max-budget-usd --allowedTools --no-session-persistence --bare; do
      if grep -q -w -- "${flag}" "${TMPDIR}/claude-help"; then echo "claude --help lists ${flag}"; else echo "claude --help does NOT list ${flag}"; fi
    done
    for flag in --json --model --sandbox --skip-git-repo-check --ephemeral --ignore-user-config; do
      if grep -q -w -- "${flag}" "${TMPDIR}/codex-help"; then echo "codex exec --help lists ${flag}"; else echo "codex exec --help does NOT list ${flag}"; fi
    done
    if [ -e /etc/codex/skills ]; then echo "/etc/codex/skills exists"; exit 1; fi
    echo "/etc/codex/skills: absent"
  ' | tee "${dir}/agents.txt"
}

cmd_live() {
  local skill="" instructions="" limit="" yes=false
  while [ $# -gt 0 ]; do
    case "$1" in
      --skill) skill="$2"; shift 2 ;;
      --instructions) instructions="$2"; shift 2 ;;
      --limit) limit="$2"; shift 2 ;;
      --yes) yes=true; shift ;;
      *) die "live: unknown argument $1" ;;
    esac
  done
  if [ -z "${skill}" ] || [ -z "${instructions}" ]; then
    die "live needs --skill NAME --instructions FILE"
  fi
  [[ "${skill}" =~ ^[a-z0-9-]+$ ]] || die "live: --skill must be a skill name (a-z, 0-9, -)"
  [ -z "${limit}" ] || [[ "${limit}" =~ ^[0-9]+$ ]] || die "live: --limit must be a number"
  [ -f "${instructions}" ] || die "live: ${instructions} not found"
  export_ai
  local prompts
  prompts="$("$(python_bin)" -c '
import json, sys
rows = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8") if line.strip()]
print(sum(1 for r in rows if r["skill"] == sys.argv[2] and r["kind"] == "test"))
' "${EXPORT}/evaluation/benchmarks/seed/releases/1.0.0/prompts.jsonl" "${skill}")"
  [ "${prompts}" -gt 0 ] || die "live: the seed release has no test prompts for '${skill}'"
  [ -z "${limit}" ] || [ "${limit}" = 0 ] || [ "${limit}" -ge "${prompts}" ] || prompts="${limit}"
  local stamp
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  cat >&2 << EOF
sandbox: live AI-16 run (plan)
  ai/ commit     ${SANDBOX_AI_REF}
  release        seed 1.0.0 (${RELEASE})
  skill          ${skill}: ${prompts} test prompts -> ${prompts} x 2 answers + up to ${prompts} x 2 judge calls
  instructions   ${instructions} (sent in on stdin, never mounted)
  key            OPENROUTER_API_KEY from this shell -> the openrouter key file, emptied on exit
  network        the sandbox's proxy: openrouter.ai, api.anthropic.com, api.openai.com only
  output         ${OUT}/live-${stamp}/ (report.json, predictions.jsonl, report.md)
  in the box     python -m evaluation.harness run --release ${RELEASE} --skill ${skill}
                   --instructions /work/in/instructions.md --live --out /work/out/run${limit:+ --limit ${limit}}
EOF
  if [ "${yes}" != true ]; then
    log "plan only: nothing was started. Add --yes to make the live calls (they cost money)."
    return 0
  fi
  [ -n "${OPENROUTER_API_KEY:-}" ] || die "live: OPENROUTER_API_KEY is not set in this shell"
  local dir="${OUT}/live-${stamp}" code=0
  mkdir -p "${dir}"
  trap cleanup EXIT
  reset_keys
  (umask 022 && printf '%s' "${OPENROUTER_API_KEY}" > "${SECRETS}/openrouter_api_key")
  export SANDBOX_KEYS=openrouter SANDBOX_LLM_BACKEND=litellm
  compose up --detach --wait --wait-timeout 60 egress-proxy
  # shellcheck disable=SC2016  # expanded by the shell inside the box, not here
  compose run --rm -T sandbox sh -eu -c '
    mkdir -p /work/in /work/out
    cat > /work/in/instructions.md
    code=0
    python -m evaluation.harness run --release "$1" --skill "$2" \
      --instructions /work/in/instructions.md --live --out /work/out/run ${3:+--limit "$3"} >&2 || code=$?
    tar -C /work/out -cf - run
    exit "${code}"
  ' sh "${RELEASE}" "${skill}" "${limit}" < "${instructions}" > "${dir}/out.tar" || code=$?
  tar -x -C "${dir}" < "${dir}/out.tar" && rm "${dir}/out.tar"
  compose logs --no-color egress-proxy > "${dir}/proxy.log" 2>&1
  log "live run finished with exit ${code}: ${dir}"
  return "${code}"
}

case "${1:-}" in
  build) shift; cmd_build "$@" ;;
  check) cmd_check ;;
  fake) cmd_fake ;;
  agents) cmd_agents ;;
  live) shift; cmd_live "$@" ;;
  down) compose down --remove-orphans ;;
  *) sed -n '2,20p' "$0" >&2; exit 2 ;;
esac
