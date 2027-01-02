"""AI's environment profile in the worker (ai/core/ops/environments.yaml).

AI keeps its per-environment limits in one file: the budget per skill (production: $0.50), the
budget and the deadline per step (production: analyze $0.10, clarify $0.10, design $0.30; 120,
120 and 600 s), the rate limits per model role, the input and output caps and the quality sample
rate. They are in force only in a process that applies the profile
(core.ops.settings.apply_environment); without it, AI's limits are all unset. The RQ jobs that
call AI (design runs, benchmark runs) apply it here, once per process, for SKILLFORGE_ENV
(dev when unset; staging and production deploy with their own).

apply_environment() also sets the profile's backend variables, but only where they are unset
(os.environ.setdefault): compose's and production.env's values win. startup() is not used: it
refuses a profile whose every key is not set (production lists SKILLFORGE_SEARCH=brave, whose key
the live path does not use), so it would stop the worker for a setting it never reads.

Fake pipeline mode (SKILLFORGE_PIPELINE=fake, compose's default) calls no model: nothing is
applied, so the dev profile can't turn an unset SKILLFORGE_LLM_BACKEND into a live one.
"""

import logging
import os
import threading

from backend.app.pipeline.core_adapter import PipelineUnavailable, import_ai_module

logger = logging.getLogger("skillforge.ai_environment")

_lock = threading.Lock()
_applied: str | None = None


def _fake_pipeline() -> bool:
    return os.getenv("SKILLFORGE_PIPELINE", "real").strip().lower() == "fake"


def apply_ai_environment() -> str | None:
    """Apply AI's profile for SKILLFORGE_ENV once in this process; return its name.

    None when nothing is applied: fake pipeline mode, or an ai/ package without core.ops (then
    AI's limits stay unset and Backend's USER_SKILL_BUDGET_USD is the only budget)."""
    global _applied
    if _fake_pipeline():
        return None
    with _lock:
        if _applied is not None:
            return _applied
        try:
            settings = import_ai_module("core.ops.settings")
        except PipelineUnavailable:
            logger.warning(
                "AI's environment profile is not applied: core.ops is not installed; "
                "AI's step budgets and deadlines are not in force"
            )
            return None
        settings.apply_environment()
        _applied = settings.env_name()
        limits = import_ai_module("core.llm").get_limits()
        logger.info(
            "AI environment profile %s applied: skill budget %s USD, step budgets %s",
            _applied,
            limits.skill_budget_usd,
            dict(limits.step_budget_usd),
        )
        return _applied


def reset_for_tests() -> None:
    global _applied
    with _lock:
        _applied = None
