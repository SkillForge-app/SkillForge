from importlib import import_module
from types import ModuleType


class OptimizerUnavailable(RuntimeError):
    """The AI optimization engine is unavailable."""


def load_optimizer() -> tuple[ModuleType, ModuleType, ModuleType]:
    """Load the AI-23 optimizer and its dependencies lazily."""

    try:
        optimizer = import_module("core.optimizer")
        feedback = import_module("core.feedback")
        comparison = import_module(
            "evaluation.harness.comparison"
        )
    except ImportError as exc:
        raise OptimizerUnavailable(
            "AI-23 optimization dependencies are unavailable."
        ) from exc

    return optimizer, feedback, comparison


def optimizer_available() -> bool:
    """Check whether optimization dependencies can be imported."""

    try:
        load_optimizer()
    except OptimizerUnavailable:
        return False

    return True


async def generate_optimized_candidate(
    original,
    work_item,
    *,
    benchmark_analysis=None,
):
    """Generate an optimized SkillSpec using AI-23."""

    load_optimizer()

    generator = import_module("core.optimizer.generate")

    return await generator.generate_candidate(
        original,
        work_item,
        benchmark_analysis=benchmark_analysis,
    )


def compare_evaluation_reports(
    baseline,
    candidate,
    *,
    calibration=None,
):
    """Compare baseline and candidate evaluation reports."""

    _, _, comparison = load_optimizer()

    return comparison.compare_reports(
        baseline,
        candidate,
        calibration=calibration,
    )


def build_optimization_plan(
    priorities_data,
    *,
    skill,
    version,
):
    """Validate AI-24 priorities and build an AI-23 plan."""

    optimizer, _, _ = load_optimizer()

    feedback_types = import_module("core.feedback.types")

    priorities = feedback_types.PrioritiesFile.model_validate(
        priorities_data
    )

    return optimizer.plan_optimization(
        priorities,
        skill=skill,
        version=version,
    )


def validate_original_spec(spec_data: dict):
    """Validate and return the original SkillSpec."""

    spec_module = import_module("core.spec")

    result = spec_module.validate_spec(spec_data)

    if not result.ok or result.spec is None:
        raise ValueError(
            "Original SkillSpec validation failed."
        )

    return result.spec


def load_configured_priorities() -> dict:
    """Load server-configured optimization priorities."""

    import json
    from pathlib import Path

    from backend.app.core.config import settings

    if not settings.OPTIMIZATION_PRIORITIES_FILE:
        raise OptimizerUnavailable(
            "Optimization priorities are not configured."
        )

    path = Path(settings.OPTIMIZATION_PRIORITIES_FILE)

    if not path.is_file():
        raise OptimizerUnavailable(
            "Optimization priorities are unavailable."
        )

    data = json.loads(path.read_text(encoding="utf-8"))

    if not isinstance(data, dict):
        raise ValueError("Invalid optimization priorities.")

    return data