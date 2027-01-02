"""The worker's startup check (OPS-03): the model, the LLM mode and AI's environment advice.

    python /app/devops/worker_check.py --once   # check and exit 0, or exit 1 (the `worker` service's
                                                # first step, before `rq worker`; CI; smoke tests)
    python /app/devops/worker_check.py          # check, then wait (kept for manual debugging)
    python /app/devops/worker_check.py --require-knowledge
                                                # only the knowledge base: exit 1 when a real-mode
                                                # worker sees no chunk (devops/deploy/deploy.sh)

1. The pinned embedding model must already be in SKILLFORGE_MODEL_CACHE (the `models` volume,
   written only by the model-init service). Nothing is ever downloaded here: a missing or
   corrupt model exits 1 with a message that says how to fix it, and the worker does not start.
2. The model is loaded and embeds one sentence, through the same gateway call the pipeline
   uses (core.llm.embed_sync), with HF_HUB_OFFLINE=1 and no network needed.

3. It logs the LLM mode (fake or live, from SKILLFORGE_PIPELINE / SKILLFORGE_LLM_BACKEND and
   whether OPENROUTER_API_KEY is set) and the warnings of AI's own startup check
   (core.ops.settings.check_environment). Both name variables, never their values.

--require-knowledge checks only DE's knowledge base, the way retrieval reads it (the worker's
SKILLFORGE_VECTOR_STORE / SKILLFORGE_PGVECTOR_DSN / SKILLFORGE_PGVECTOR_TABLE: the read-only role
and the knowledge.knowledge_chunks view). In real pipeline mode an empty base means every design
has no passages, so no references and no sources: exit 1. No model is loaded for it. The deploy
runs it after seeding (deploy.sh, "knowledge"). Fake mode, or a fake retriever, needs no base: exit 0.
"""

import argparse
import math
import os
import signal
import sys

ROLE = "embedding"


def check() -> str:
    from core.llm import ConfigError, embed_sync, load_config
    from core.llm.local_embed import ensure_model

    role = load_config().role(ROLE)
    if role.local is None:
        raise SystemExit(f"worker: role {ROLE!r} is not a local model ({role.model})")
    try:
        folder = ensure_model(role.local, download=False)  # never downloads
    except ConfigError as exc:
        cache = os.environ.get("SKILLFORGE_MODEL_CACHE", "(SKILLFORGE_MODEL_CACHE not set)")
        print(
            f"worker: the embedding model is not ready in {cache}: {exc}. In compose, the "
            "model-init service downloads it into the `models` volume "
            "(docker compose --profile worker run --rm model-init).",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    [vector] = embed_sync(["worker model check"], model_role=ROLE)
    if len(vector) != (role.dimensions or len(vector)) or not all(map(math.isfinite, vector)):
        raise SystemExit(f"worker: the model gave a bad vector ({len(vector)} values)")
    offline = os.environ.get("HF_HUB_OFFLINE") == "1"
    return (
        f"worker: model ok ({role.model}, {len(vector)} dims, "
        f"{'offline' if offline else 'HF_HUB_OFFLINE not set'}) from {folder}"
    )


def llm_mode() -> str:
    """The LLM mode, in one line for the logs. Says whether the key is set, never what it is."""
    pipeline = os.environ.get("SKILLFORGE_PIPELINE", "").strip().lower()
    backend = os.environ.get("SKILLFORGE_LLM_BACKEND", "").strip().lower()
    switches = (
        f"SKILLFORGE_PIPELINE={pipeline or '(unset)'}, "
        f"SKILLFORGE_LLM_BACKEND={backend or '(unset)'}"
    )
    if "fake" in (pipeline, backend):
        return (
            "worker: LLM mode FAKE: no model is called; answers are the canned examples in "
            f"ai/examples/ ({switches})"
        )
    if os.environ.get("OPENROUTER_API_KEY"):
        return f"worker: LLM mode LIVE: OpenRouter, OPENROUTER_API_KEY is set ({switches})"
    return (
        "worker: LLM mode LIVE, but OPENROUTER_API_KEY is not set: model calls will fail "
        f"({switches})"
    )


def knowledge_not_needed() -> str | None:
    """Why this worker reads no knowledge base (fake pipeline or fake retriever), or None."""
    for name in ("SKILLFORGE_PIPELINE", "SKILLFORGE_RETRIEVER"):
        if os.environ.get(name, "").strip().lower() == "fake":
            return f"{name}=fake"
    return None


def knowledge() -> tuple[bool, str]:
    """(ok, one line for the logs). Counts the chunks retrieval can see, with the worker's own
    settings. The connection string is never printed, nor an error's text (it can quote it)."""
    reason = knowledge_not_needed()
    if reason:
        return True, f"worker: knowledge base not needed ({reason})"
    from core.knowledge.store import check_model, store_from_env
    from core.llm import ConfigError, load_config

    try:
        store = store_from_env()
        info = store.info()
    except ConfigError as exc:
        return False, f"worker: knowledge base not readable: {exc}"
    except Exception as exc:  # noqa: BLE001 -- a driver error's text can quote the DSN
        return False, f"worker: knowledge base not readable ({type(exc).__name__})"
    where = os.environ.get("SKILLFORGE_PGVECTOR_TABLE") or type(store).__name__
    if info.count == 0:
        return False, (
            f"worker: knowledge base EMPTY ({where}: 0 chunks): real-mode designs get no passages, "
            "so no references and no sources. Load the starter set: "
            "python -m skillforge_data.seed_knowledge --apply --if-empty (data/docs/runbook.md)"
        )
    role = load_config().role(ROLE)
    try:
        check_model(info, role.model, role.dimensions or 0)
    except ConfigError as exc:
        return False, f"worker: knowledge base does not match the embedding model: {exc}"
    return True, f"worker: knowledge ok ({where}: {info.count} chunks, {info.model})"


def environment_problems() -> list[str]:
    """AI's startup check (core.ops.settings). Advice here: the model check above is the gate."""
    try:
        from core.ops.settings import check_environment

        return [str(problem) for problem in check_environment()]
    except Exception as exc:  # noqa: BLE001 -- never let the advice stop the worker
        return [f"warning environment check could not run ({type(exc).__name__})"]


def main() -> int:
    parser = argparse.ArgumentParser(prog="worker_check.py")
    parser.add_argument("--once", action="store_true", help="check and exit (no waiting)")
    parser.add_argument(
        "--require-knowledge",
        action="store_true",
        help="check only the knowledge base, then exit: 1 when a real-mode worker sees no chunk",
    )
    args = parser.parse_args()
    if args.require_knowledge:
        ok, line = knowledge()
        print(line, flush=True)
        return 0 if ok else 1
    print(check(), flush=True)
    print(llm_mode(), flush=True)
    for problem in environment_problems():
        print(f"worker: environment {problem}", flush=True)
    if args.once:
        return 0
    print("worker: checked; waiting (stop with Ctrl-C or SIGTERM)", flush=True)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    while True:
        signal.pause()


if __name__ == "__main__":
    sys.exit(main())
