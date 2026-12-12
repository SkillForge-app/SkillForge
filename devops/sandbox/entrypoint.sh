#!/bin/sh
# The evaluation sandbox's entrypoint (OPS-14). Makes the run's folders inside the one writable place
# (/work, a tmpfs that lives as long as this container), exports the API keys this run asked for, then
# runs the command.
#
# Keys: compose mounts three file secrets, /run/secrets/{openrouter,anthropic,openai}_api_key, empty
# unless the run is live (devops/sandbox/sandbox.sh writes them). SANDBOX_KEYS names the ones to
# export (names only, never values), so a run gets only the key it needs:
#   openrouter -> OPENROUTER_API_KEY   the AI-16 harness (ai/core/llm/models.yaml)
#   anthropic  -> ANTHROPIC_API_KEY    claude -p (ai/docs/ai/execution-recipes.md, section 2)
#   openai     -> CODEX_API_KEY        codex exec (section 3)
# A named key whose file is empty stops the run. The value is never printed: no `set -x`, no echo.
# Why files and not `environment:`: environment is in `docker inspect`; a secret file is not.
set -eu

umask 077
mkdir -p "${HOME:?}" "${TMPDIR:?}"

for name in ${SANDBOX_KEYS:-}; do
  case "${name}" in
    openrouter) var=OPENROUTER_API_KEY ;;
    anthropic) var=ANTHROPIC_API_KEY ;;
    openai) var=CODEX_API_KEY ;;
    *) echo "sandbox: unknown key '${name}' in SANDBOX_KEYS (openrouter, anthropic, openai)" >&2; exit 2 ;;
  esac
  file="/run/secrets/${name}_api_key"
  if [ ! -s "${file}" ]; then
    echo "sandbox: SANDBOX_KEYS names ${name}, but ${file} is empty" >&2
    exit 2
  fi
  value="$(cat "${file}")"
  export "${var}=${value}"
done
unset name var file value

exec "$@"
