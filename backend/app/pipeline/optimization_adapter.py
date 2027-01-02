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


def candidate_safety_exceptions():
    """Return AI safety exceptions without importing AI at startup."""
    from importlib import import_module

    safety = import_module("core.analysis.safety")
    errors = import_module("core.llm.errors")

    return (
        safety.SpecRejected,
        safety.RequestBlocked,
        safety.SafetyUnavailable,
        errors.BudgetExceeded,
    )


def candidate_usage_context():
    """Track candidate usage inside the existing run budget."""
    from importlib import import_module

    usage = import_module("core.llm.usage")
    return usage.track_usage()


async def generate_candidate_with_evidence(
    original,
    item,
    *,
    benchmark_analysis=None,
):
    """Generate a candidate and capture its safety and usage evidence."""
    from dataclasses import asdict

    with candidate_usage_context() as usage:
        result = await generate_optimized_candidate(
            original,
            item,
            benchmark_analysis=benchmark_analysis,
        )

    if result.safety.verdict != "allow":
        raise ValueError("Candidate has no valid safety clearance.")

    return {
        "spec_data": result.spec.model_dump(mode="json"),
        "safety": {
            "verdict": result.safety.verdict,
            "category": getattr(result.safety, "category", None),
            "conditions": list(result.safety.conditions),
        },
        "generation_usage": asdict(usage),
    }


def candidate_processing_exceptions() -> dict[str, tuple[type[Exception], ...]]:
    """Load recoverable candidate errors lazily."""
    candidate = import_module("core.optimizer.candidate")
    generator = import_module("core.optimizer.generate")
    errors = import_module("core.llm.errors")
    comparison = import_module("evaluation.harness.comparison")

    validation_errors = [candidate.CandidateValidationError]

    generation_error = getattr(generator, "CandidateGenerationError", None)
    if generation_error is not None:
        validation_errors.append(generation_error)

    return {
        "candidate_validation_failed": tuple(validation_errors),
        "invalid_model_output": (errors.LLMOutputInvalid,),
        "provider_unavailable": (errors.LLMUnavailable,),
        "comparison_failed": (comparison.ReportComparisonError,),
    }


def candidate_rejection_code(exc: Exception) -> str | None:
    """Classify known recoverable errors without hiding unexpected failures."""
    for code, error_types in candidate_processing_exceptions().items():
        if isinstance(exc, error_types):
            return code
    return None
