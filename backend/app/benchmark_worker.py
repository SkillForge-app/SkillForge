import asyncio
import hashlib
import logging
import os
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

from rq.timeouts import JobTimeoutException

from backend.app.pipeline.evaluation_adapter import (
    backend_env_name,
    load_skill,
    resolve_release_dir,
    run_benchmark,
    set_gateway,
    skill_run,
    write_report,
)

from backend.app.compiler.compilers.claude_compiler import ClaudeCompiler
from backend.app.compiler.compilers.codex_compiler import CodexCompiler
from backend.app.compiler.platform_schema import (
    CLAUDE_CODE_SCHEMA,
    CODEX_SCHEMA,
)

from backend.app.services.job_safety import ensure_job_safe
from backend.app.core.config import settings  # noqa: E402
from backend.app.core.benchmark_security import (  # noqa: E402
    validate_benchmark_config,
    validate_dataset_version,
)

from backend.app.db.models import (  # noqa: E402
    EvaluationArtifact,
    EvaluationRun,
    EvaluationScore,
    EvaluationTask,
    SpecVersion,
)

from backend.app.db.session import SessionLocal
from backend.app.services.initialization_retry import (
    retry_initialization,
)
from backend.app.core.job_platform import classify_platform
from backend.app.core.job_cost import read_usage_cost  # noqa: E402
from backend.app.core.job_observability import (  # noqa: E402
    JobObservation,
    observe_queue_job,
)

from backend.app.services.screening_usage import (
    merge_screening_usage,
    require_screening_cost,
)


logger = logging.getLogger("skillforge.benchmark_worker")

COMPILERS = {
    "claude_code": (ClaudeCompiler, CLAUDE_CODE_SCHEMA),
    "codex": (CodexCompiler, CODEX_SCHEMA),
}


def get_ai_budget_limit() -> float | None:
    """AI's budget per skill from its environment profile (production: 0.50), or None when no
    profile is in force (then Backend's USER_SKILL_BUDGET_USD alone caps the run)."""
    from backend.app.pipeline.ai_environment import apply_ai_environment

    apply_ai_environment()
    from core.llm import get_limits

    limit = get_limits().skill_budget_usd

    if limit is None:
        return None

    return float(limit)


def _flatten_metrics(value, prefix=""):
    flattened = {}

    if isinstance(value, dict):
        for key, item in value.items():
            name = f"{prefix}.{key}" if prefix else str(key)
            flattened.update(_flatten_metrics(item, name))

    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        flattened[prefix] = float(value)

    return flattened


def run_benchmark_job(run_id: str) -> None:
    with observe_queue_job("benchmark", run_id) as observation:
        _execute_benchmark_job(run_id, observation)


def _execute_benchmark_job(
    run_id: str,
    observation: JobObservation,
) -> None:
    db = SessionLocal()
    screening_usage = {}
    usage_data = None

    try:
        run = db.get(EvaluationRun, UUID(run_id))

        if run is None or run.status != "queued":
            logger.warning("Benchmark run %s is missing or not queued", run_id)
            return

        if run.live and not settings.EVALUATION_LIVE_ENABLED:
            raise ValueError("Live evaluation is disabled.")

        observation.platform = classify_platform(run.platform)
        run.status = "running"
        run.started_at = datetime.now(timezone.utc)
        db.commit()

        task = db.get(EvaluationTask, run.task_id)

        spec_version = (
            db.get(SpecVersion, run.spec_version_id)
            if run.spec_version_id else None
        )

        if task is None:
            raise ValueError("Benchmark task was not found.")

        if spec_version is None:
            raise ValueError("Spec version was not found.")

        ensure_job_safe(
            db,
            spec_version.spec_data,
            run.safety_conditions,
            run.screening_usage,
        )

        config = dict(task.config or {})
        config.update(run.config or {})
        validate_benchmark_config(config)

        from backend.app.services.usage_limits import resolve_skill_budget

        budget_usd = resolve_skill_budget(
            config.get("budget_usd"),
            get_ai_budget_limit(),
        )

        spent_usd = require_screening_cost(run.screening_usage)
        screening_usage = dict(run.screening_usage or {})

        usage_data = dict(screening_usage)
        observation.cost_usd = spent_usd

        if spent_usd >= budget_usd:
            raise ValueError("Skill budget exceeded before benchmark.")

        compiler_entry = (
            COMPILERS.get(run.platform)
            if run.platform is not None else None
        )

        if compiler_entry is None:
            raise ValueError(f"Unsupported platform: {run.platform}")

        compiler_class, platform_schema = compiler_entry

        generated_files = compiler_class().compile(
            spec_version.spec_data,
            descriptions=spec_version.descriptions,
            reference_files=spec_version.reference_files,
        )

        instruction_file = platform_schema.instruction_file

        if instruction_file not in generated_files:
            raise ValueError(
                f"Compiler did not generate {instruction_file}"
            )

        instructions = generated_files[instruction_file]

        instructions_hash = hashlib.sha256(
            instructions.encode("utf-8")
        ).hexdigest()

        run.instructions_hash = instructions_hash
        db.commit()

        skill_name = config.get("skill_name", "ai-engineer")

        dataset_version = validate_dataset_version(
            task.dataset_version
            or config.get("dataset_version")
            or "1.0.0"
        )

        release_dir = resolve_release_dir(
            dataset_version,
            config.get("release_dir"),
        )

        benchmark = retry_initialization(
            lambda: load_skill(release_dir, skill_name)
        )

        output_dir = (
            Path(settings.ARTIFACTS_DIR)
            / "benchmark_runs"
            / str(run.id)
        )

        output_dir.mkdir(parents=True, exist_ok=False)

        concurrency = int(config.get("concurrency", 2))

        backend_env = backend_env_name()
        previous_backend = os.environ.get(backend_env)

        os.environ[backend_env] = "litellm" if run.live else "fake"

        set_gateway(None)

        try:
            with skill_run(
                str(run.id),
                spent_usd=spent_usd,
                budget_usd=budget_usd,
            ) as usage_context:
                try:
                    report, results = asyncio.run(
                        run_benchmark(
                            benchmark,
                            instructions,
                            live=run.live,
                            concurrency=concurrency,
                        )
                    )

                finally:
                    usage_data = merge_screening_usage(
                        screening_usage,
                        asdict(usage_context.totals),
                    )

                    observation.cost_usd = read_usage_cost(usage_data)

        finally:
            set_gateway(None)

            if previous_backend is None:
                os.environ.pop(backend_env, None)
            else:
                os.environ[backend_env] = previous_backend

        write_report(report, results, output_dir, reserved=True)

        report_path = output_dir / "report.json"

        if not report_path.is_file():
            raise RuntimeError("Harness did not generate report.json")

        report_sha256 = hashlib.sha256(
            report_path.read_bytes()
        ).hexdigest()

        report_data = asdict(report)

        report_data["report_sha256"] = report_sha256
        report_data["instructions_hash"] = instructions_hash
        report_data["platform"] = run.platform

        usage_data = merge_screening_usage(
            screening_usage,
            asdict(usage_context.totals),
        )

        observation.cost_usd = read_usage_cost(usage_data)

        calibration = report_data.get("calibration") or {}

        calibration_passed = (
            calibration.get("passed") is True
            or calibration.get("status") == "passed"
        )

        if calibration.get("status") == "hybrid_labels":
            calibration_status = "hybrid_labels"

        elif calibration.get("status") == "failed":
            calibration_status = "failed"

        elif calibration_passed:
            calibration_status = "passed"

        else:
            calibration_status = "not_calibrated"

        run.report_data = report_data
        run.usage = usage_data

        run.summary = {
            "harness_status": report.status,
            "skill": skill_name,
            "platform": run.platform,
            "dataset_version": dataset_version,
            "report_sha256": report_sha256,
            "instructions_hash": instructions_hash,
            "calibration_status": calibration_status,
            "ai18_decision": "needs_review",
        }

        run.gates = {
            "calibration_status": calibration_status,
            "ai18_decision": "needs_review",
        }

        for metric_name, metric_value in _flatten_metrics(
            report.metrics
        ).items():
            db.add(
                EvaluationScore(
                    run_id=run.id,
                    metric_name=metric_name,
                    metric_value=metric_value,
                    details={
                        "skill": skill_name,
                        "platform": run.platform,
                        "calibration_status": calibration_status,
                    },
                )
            )

        artifacts_root = Path(settings.ARTIFACTS_DIR).resolve()

        for path in sorted(output_dir.iterdir()):
            if not path.is_file():
                continue

            content_hash = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()

            relative_path = path.resolve().relative_to(
                artifacts_root
            ).as_posix()

            db.add(
                EvaluationArtifact(
                    run_id=run.id,
                    artifact_type=path.suffix.lstrip(".") or "file",
                    file_path=relative_path,
                    storage_url=relative_path,
                    content_hash=content_hash,
                    artifact_metadata={
                        "filename": path.name,
                        "report_sha256": report_sha256,
                    },
                )
            )

        # The DB status constraint does not include completed_with_errors.
        run.status = (
            "failed" if report.status == "failed" else "completed"
        )

        run.completed_at = datetime.now(timezone.utc)

        db.commit()

        observation.status = run.status

        logger.info(
            "Benchmark run %s finished: harness=%s report_sha256=%s",
            run_id,
            report.status,
            report_sha256,
        )

    except JobTimeoutException:
        db.rollback()
        raise

    except Exception as exc:
        observation.status = "failed"
        db.rollback()

        run = db.get(EvaluationRun, UUID(run_id))

        if run is not None:
            if usage_data is not None:
                run.usage = usage_data

            run.status = "failed"
            run.error_message = (
                "worker_failure: Benchmark execution failed unexpectedly."
            )
            run.completed_at = datetime.now(timezone.utc)

            db.commit()

        logger.error(
            "Benchmark run %s failed: %s",
            run_id,
            type(exc).__name__,
        )

    finally:
        db.close()


if __name__ == "__main__":
    from backend.app.services.worker_runtime import run_queue_worker

    logging.basicConfig(level=logging.INFO)
    run_queue_worker()