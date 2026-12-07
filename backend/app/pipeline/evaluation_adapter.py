"""Lazy adapter for the AI evaluation harness."""

import re
from importlib import import_module
from pathlib import Path
from typing import Any

from backend.app.pipeline.core_adapter import PipelineUnavailable


def _import_evaluation() -> Any:
    try:
        return import_module("evaluation")
    except ImportError as exc:
        raise PipelineUnavailable(
            "AI evaluation package is unavailable."
        ) from exc


def _import_ai_module(name: str) -> Any:
    try:
        return import_module(name)
    except ImportError as exc:
        raise PipelineUnavailable(
            "AI evaluation dependencies are unavailable."
        ) from exc


def evaluation_root() -> Path:
    evaluation = _import_evaluation()
    return Path(evaluation.__file__).resolve().parent


def resolve_release_dir(
    dataset_version: str,
    configured_path: str | None = None,
) -> Path:
    if configured_path is not None:
        raise ValueError(
            "Custom dataset release paths are not allowed."
        )

    if not isinstance(dataset_version, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}",
        dataset_version,
    ):
        raise ValueError("Invalid dataset version.")

    root = (
        evaluation_root()
        / "benchmarks"
        / "seed"
        / "releases"
    ).resolve()

    expected_release = root / dataset_version
    release = expected_release.resolve()

    if release != expected_release or release.parent != root:
        raise ValueError("Invalid dataset release path.")

    return release


def backend_env_name() -> str:
    gateway = _import_ai_module("core.llm.gateway")
    return str(gateway.BACKEND_ENV)


def set_gateway(gateway: Any) -> None:
    module = _import_ai_module("core.llm.gateway")
    module.set_gateway(gateway)


def skill_run(*args: Any, **kwargs: Any) -> Any:
    module = _import_ai_module("core.llm.usage")
    return module.skill_run(*args, **kwargs)


def load_skill(*args: Any, **kwargs: Any) -> Any:
    module = _import_ai_module("evaluation.harness.data")
    return module.load_skill(*args, **kwargs)


async def run_benchmark(*args: Any, **kwargs: Any) -> Any:
    module = _import_ai_module("evaluation.harness.evaluate")
    return await module.run_benchmark(*args, **kwargs)


def write_report(*args: Any, **kwargs: Any) -> None:
    module = _import_ai_module("evaluation.harness.evaluate")
    module.write_report(*args, **kwargs)
