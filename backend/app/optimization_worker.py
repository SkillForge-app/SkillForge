from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.db.models import OptimizationRun


def claim_optimization_run(
    db: Session,
    run_id: UUID,
) -> OptimizationRun | None:
    """Atomically claim a queued optimization job."""

    statement = (
        select(OptimizationRun)
        .where(OptimizationRun.id == run_id)
        .with_for_update()
    )

    run = db.scalar(statement)

    if run is None or run.status != "queued":
        db.rollback()
        return None

    run.status = "running"
    run.started_at = datetime.now(timezone.utc)

    db.commit()

    return run


def fail_optimization_run(
    db: Session,
    run_id: UUID,
    *,
    usage: dict | None = None,
) -> None:
    """Mark an active optimization job as failed."""

    db.rollback()

    statement = (
        select(OptimizationRun)
        .where(OptimizationRun.id == run_id)
        .with_for_update()
    )

    run = db.scalar(statement)

    if run is None or run.status not in ("queued", "running"):
        db.rollback()
        return

    if usage is not None:
        run.usage = usage

    run.status = "failed"
    run.error_message = (
        "worker_failure: Optimization execution failed."
    )
    run.completed_at = datetime.now(timezone.utc)

    db.commit()


async def generate_candidates(
    original,
    plan,
    *,
    benchmark_analysis: str | None = None,
    max_candidates: int = 3,
) -> list[dict]:
    """Generate bounded optimization candidates."""

    from backend.app.pipeline.optimization_adapter import (
        generate_optimized_candidate,
    )

    if not 1 <= max_candidates <= 3:
        raise ValueError("Invalid candidate limit.")

    candidates: list[dict] = []

    for item in plan.work_items:
        if len(candidates) >= max_candidates:
            break

        if item.needs_benchmark_analysis and not benchmark_analysis:
            continue

        candidate = await generate_optimized_candidate(
            original,
            item,
            benchmark_analysis=benchmark_analysis,
        )

        candidates.append(
            {
                "priority_rank": item.priority.rank,
                "area": item.priority.area,
                "spec_data": candidate.model_dump(mode="json"),
            }
        )

    return candidates



async def evaluate_candidate(
    benchmark,
    instructions: str,
    baseline_report: dict,
    *,
    live: bool = False,
    concurrency: int = 2,
    calibration: dict | None = None,
) -> dict:
    """Evaluate a candidate and compare it with the baseline."""

    import hashlib
    from dataclasses import asdict

    from backend.app.pipeline.evaluation_adapter import (
        run_benchmark,
    )
    from backend.app.pipeline.optimization_adapter import (
        compare_evaluation_reports,
    )

    if not 1 <= concurrency <= 8:
        raise ValueError("Invalid benchmark concurrency.")

    report, _ = await run_benchmark(
        benchmark,
        instructions,
        live=live,
        concurrency=concurrency,
    )

    report_data = asdict(report)

    report_data["instructions_hash"] = hashlib.sha256(
        instructions.encode("utf-8")
    ).hexdigest()

    comparison = compare_evaluation_reports(
        baseline_report,
        report_data,
        calibration=calibration,
    )

    return {
        "report": report_data,
        "comparison": comparison,
    }


def run_optimization_job(run_id: str) -> None:
    """Entry point for queued optimization jobs."""

    from backend.app.db.session import SessionLocal

    job_id = UUID(run_id)

    with SessionLocal() as db:
        run = claim_optimization_run(db, job_id)

        if run is None:
            return

        try:
            execute_optimization_run(db, run)
        except Exception:
            usage = dict(run.usage or {})
            fail_optimization_run(
                db,
                job_id,
                usage=usage,
            )
            raise


def execute_optimization_run(
    db: Session,
    run: OptimizationRun,
) -> None:
    """Execute the optimization pipeline."""

    import asyncio
    import os
    from dataclasses import asdict

    from backend.app.benchmark_worker import get_ai_budget_limit
    from backend.app.core.config import settings
    from backend.app.pipeline.evaluation_adapter import (
        backend_env_name,
        set_gateway,
        skill_run,
    )
    from backend.app.services.usage_limits import resolve_skill_budget

    if not settings.OPTIMIZATION_ENABLED:
        raise RuntimeError("Optimization is disabled.")

    context = prepare_optimization_context(db, run)
    evaluation = context["evaluation"]

    if evaluation.live:
        raise ValueError("Live optimization is not enabled.")

    budget_usd = resolve_skill_budget(
        context["config"].get("budget_usd"),
        get_ai_budget_limit(),
    )

    backend_env = backend_env_name()
    previous_backend = os.environ.get(backend_env)

    os.environ[backend_env] = "fake"

    set_gateway(None)

    try:
        with skill_run(
            str(run.id),
            spent_usd=0.0,
            budget_usd=budget_usd,
        ) as usage_context:
            try:
                results = asyncio.run(
                    process_optimization_candidates(
                        db,
                        context,
                    )
                )
            finally:
                run.usage = asdict(usage_context.totals)

        run.result_data = {
            "candidates": results,
            "baseline_evaluation_id": str(evaluation.id),
        }

        run.summary = {
            "candidate_count": len(results),
            "mode": "fake",
            "decision": "baseline_retained",
            "promotion_allowed": False,
        }

        run.best_spec_version_id = None
        run.status = "completed"
        run.completed_at = datetime.now(timezone.utc)

        db.commit()

    finally:
        set_gateway(None)

        if previous_backend is None:
            os.environ.pop(backend_env, None)
        else:
            os.environ[backend_env] = previous_backend


def load_optimization_baseline(
    db: Session,
    run: OptimizationRun,
):
    """Load and validate the optimization baseline."""

    from backend.app.db.models import (
        EvaluationRun,
        EvaluationTask,
        SpecVersion,
    )
    from backend.app.services.job_safety import ensure_job_safe

    spec = db.get(SpecVersion, run.spec_version_id)

    evaluation = db.get(
        EvaluationRun,
        run.evaluation_run_id,
    )

    if spec is None or evaluation is None:
        raise ValueError("Optimization baseline not found.")

    if evaluation.spec_version_id != spec.id:
        raise ValueError("Baseline specification mismatch.")

    if evaluation.status != "completed":
        raise ValueError("Baseline evaluation is not completed.")

    report = evaluation.report_data

    if not report or report.get("status") != "completed":
        raise ValueError("Baseline report is incomplete.")

    if not evaluation.instructions_hash:
        raise ValueError("Baseline instructions hash is missing.")

    if report.get("instructions_hash") != evaluation.instructions_hash:
        raise ValueError("Baseline instructions hash mismatch.")

    task = db.get(EvaluationTask, evaluation.task_id)

    if task is None:
        raise ValueError("Baseline evaluation task not found.")

    ensure_job_safe(
        db,
        spec.spec_data,
        evaluation.safety_conditions,
        evaluation.screening_usage,
    )

    return spec, evaluation, task


def prepare_optimization_context(
    db: Session,
    run: OptimizationRun,
) -> dict:
    """Prepare the baseline and optimization dependencies."""

    import hashlib

    from backend.app.compiler.compilers.claude_compiler import ClaudeCompiler
    from backend.app.compiler.compilers.codex_compiler import CodexCompiler
    from backend.app.compiler.platform_schema import (
        CLAUDE_CODE_SCHEMA,
        CODEX_SCHEMA,
    )
    from backend.app.core.benchmark_security import (
        validate_benchmark_config,
        validate_dataset_version,
    )
    from backend.app.pipeline.evaluation_adapter import (
        load_skill,
        resolve_release_dir,
    )
    from backend.app.pipeline.optimization_adapter import (
        build_optimization_plan,
        load_configured_priorities,
        validate_original_spec,
    )

    spec, evaluation, task = load_optimization_baseline(
        db,
        run,
    )

    config = dict(task.config or {})
    config.update(evaluation.config or {})

    validate_benchmark_config(config)

    original = validate_original_spec(spec.spec_data)

    original_data = original.model_dump(mode="json")
    skill = original_data["skill"]

    priorities = load_configured_priorities()

    plan = build_optimization_plan(
        priorities,
        skill=skill["name"],
        version=skill["version"],
    )

    compiler_class: type[ClaudeCompiler] | type[CodexCompiler]

    if evaluation.platform == "claude_code":
        compiler_class = ClaudeCompiler
        platform_schema = CLAUDE_CODE_SCHEMA
    elif evaluation.platform == "codex":
        compiler_class = CodexCompiler
        platform_schema = CODEX_SCHEMA
    else:
        raise ValueError("Unsupported optimization platform.")

    generated_files = compiler_class().compile(
        spec.spec_data,
        descriptions=spec.descriptions,
    )

    instructions = generated_files[
        platform_schema.instruction_file
    ]

    instructions_hash = hashlib.sha256(
        instructions.encode("utf-8")
    ).hexdigest()

    if instructions_hash != evaluation.instructions_hash:
        raise ValueError("Baseline compilation has changed.")

    dataset_version = validate_dataset_version(
        task.dataset_version
        or config.get("dataset_version")
        or "1.0.0"
    )

    release_dir = resolve_release_dir(dataset_version)

    benchmark = load_skill(
        release_dir,
        config.get("skill_name", "ai-engineer"),
    )

    return {
        "spec": spec,
        "evaluation": evaluation,
        "original": original,
        "plan": plan,
        "benchmark": benchmark,
        "compiler_class": compiler_class,
        "platform_schema": platform_schema,
        "config": config,
        "dataset_version": dataset_version,
    }



async def process_optimization_candidates(
    db: Session,
    context: dict,
) -> list[dict]:
    """Generate, screen, compile and evaluate candidates."""

    import asyncio

    from backend.app.pipeline.spec_safety_adapter import (
        ensure_manual_spec_safe,
    )
    from backend.app.services.job_safety import ensure_job_safe

    evaluation = context["evaluation"]
    config = context["config"]

    candidates = await generate_candidates(
        context["original"],
        context["plan"],
        max_candidates=3,
    )

    results: list[dict] = []

    for candidate in candidates:
        spec_data = candidate["spec_data"]

        screening = await asyncio.to_thread(
            ensure_manual_spec_safe,
            spec_data,
        )

        ensure_job_safe(
            db,
            spec_data,
            screening["conditions"],
            screening["usage"],
        )

        generated_files = context["compiler_class"]().compile(
            spec_data,
            descriptions=None,
        )

        instructions = generated_files[
            context["platform_schema"].instruction_file
        ]

        result = await evaluate_candidate(
            context["benchmark"],
            instructions,
            evaluation.report_data,
            live=evaluation.live,
            concurrency=int(config.get("concurrency", 2)),
        )

        results.append(
            {
                "priority_rank": candidate["priority_rank"],
                "area": candidate["area"],
                "spec_data": spec_data,
                "screening_usage": screening["usage"],
                "report": result["report"],
                "comparison": result["comparison"],
            }
        )

    return results


