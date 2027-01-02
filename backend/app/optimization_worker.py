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
    benchmark_analysis=None,
    max_candidates=3,
):
    """Generate candidates and retain individual safety rejections."""
    from backend.app.pipeline.optimization_adapter import (
        candidate_safety_exceptions,
        candidate_rejection_code,
        generate_candidate_with_evidence,
    )

    if not 1 <= max_candidates <= 3:
        raise ValueError("max_candidates must be between 1 and 3.")

    (
        spec_rejected,
        request_blocked,
        safety_unavailable,
        budget_exceeded,
    ) = candidate_safety_exceptions()

    candidates: list[dict] = []

    for item in plan.work_items:
        if len(candidates) >= max_candidates:
            break

        if item.needs_benchmark_analysis and not benchmark_analysis:
            continue

        record = {
            "priority_rank": item.priority.rank,
            "area": item.priority.area,
        }

        try:
            evidence = await generate_candidate_with_evidence(
                original,
                item,
                benchmark_analysis=benchmark_analysis,
            )
        except budget_exceeded:
            record.update({
                "status": "rejected",
                "rejection_code": "budget_exceeded",
            })
            candidates.append(record)
            break
        except safety_unavailable:
            raise
        except spec_rejected as exc:
            record.update({
                "status": "rejected",
                "rejection_code": exc.code,
            })
        except request_blocked as exc:
            record.update({
                "status": "rejected",
                "rejection_code": "request_blocked",
                "safety": {
                    "verdict": "block",
                    "category": exc.category,
                    "conditions": list(
                        getattr(getattr(exc, "decision", None), "conditions", [])
                    ),
                },
            })
        except Exception as exc:
            code = candidate_rejection_code(exc)
            if code is None:
                raise
            record.update({
                "status": "rejected",
                "rejection_code": code,
            })
        else:
            record.update(evidence)
            record["status"] = "accepted"

        candidates.append(record)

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

    errors = report_data.get("metrics", {}).get("errors", {})
    if errors.get("budget_exceeded", 0) or errors.get("provider_unavailable", 0):
        return {
            "report": report_data,
            "comparison": None,
        }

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

        accepted = [
            item for item in results
            if item.get("status") == "accepted"
        ]

        rejected = [
            item for item in results
            if item.get("status") == "rejected"
        ]

        comparisons = [
            {
                "priority_rank": item["priority_rank"],
                "status": item["comparison"]["status"],
                "reasons": item["comparison"]["reasons"],
                "critical_items": item["comparison"]["criteria"]["critical_items"],
            }
            for item in accepted
        ]

        run.summary = {
            "candidate_count": len(accepted),
            "rejected_count": len(rejected),
            "comparisons": comparisons,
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
    db.commit()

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
    """Compile and evaluate candidates cleared by AI screening."""

    from fastapi import HTTPException

    from backend.app.pipeline.optimization_adapter import (
        candidate_rejection_code,
        candidate_safety_exceptions,
    )
    from backend.app.services.job_safety import ensure_job_clearance

    evaluation = context["evaluation"]
    config = context["config"]

    candidates = await generate_candidates(
        context["original"],
        context["plan"],
        max_candidates=3,
    )

    results: list[dict] = []

    budget_exhausted = any(
        candidate.get("rejection_code") == "budget_exceeded"
        for candidate in candidates
    )

    for candidate in candidates:
        if candidate["status"] == "rejected":
            results.append(candidate)
            continue

        if budget_exhausted:
            results.append({
                "priority_rank": candidate["priority_rank"],
                "area": candidate["area"],
                "status": "rejected",
                "rejection_code": "budget_exceeded",
            })
            continue

        spec_data = candidate["spec_data"]
        safety = candidate["safety"]

        if safety["verdict"] != "allow":
            raise ValueError("Candidate has no valid safety clearance.")

        def reject(code: str) -> dict:
            return {
                "priority_rank": candidate["priority_rank"],
                "area": candidate["area"],
                "status": "rejected",
                "rejection_code": code,
                "safety": safety,
            }

        try:
            ensure_job_clearance(
                db,
                spec_data,
                safety["conditions"],
            )
        except HTTPException as exc:
            db.rollback()
            if exc.status_code != 409:
                raise
            results.append(reject("blocklist_rejected"))
            continue

        db.commit()

        try:
            generated_files = context["compiler_class"]().compile(
                spec_data,
                descriptions=None,
            )
            instructions = generated_files[
                context["platform_schema"].instruction_file
            ]
        except ValueError:
            results.append(reject("candidate_validation_failed"))
            continue

        try:
            result = await evaluate_candidate(
                context["benchmark"],
                instructions,
                evaluation.report_data,
                live=evaluation.live,
                concurrency=int(config.get("concurrency", 2)),
            )
        except Exception as exc:
            _, _, safety_unavailable, budget_exceeded = candidate_safety_exceptions()

            if isinstance(exc, safety_unavailable):
                raise

            if isinstance(exc, budget_exceeded):
                budget_exhausted = True
                results.append(reject("budget_exceeded"))
                continue

            code = candidate_rejection_code(exc)
            if code is None:
                raise

            results.append(reject(code))
            continue

        errors = result["report"].get("metrics", {}).get("errors", {})
        if errors.get("budget_exceeded", 0):
            budget_exhausted = True
            results.append({
                "priority_rank": candidate["priority_rank"],
                "area": candidate["area"],
                "status": "rejected",
                "rejection_code": "budget_exceeded",
                "safety": safety,
            })
            continue

        if errors.get("provider_unavailable", 0):
            results.append(reject("provider_unavailable"))
            continue

        results.append(
            {
                "priority_rank": candidate["priority_rank"],
                "area": candidate["area"],
                "spec_data": spec_data,
                "status": "accepted",
                "safety": safety,
                "generation_usage": candidate["generation_usage"],
                "report": result["report"],
                "comparison": result["comparison"],
            }
        )

    return results
