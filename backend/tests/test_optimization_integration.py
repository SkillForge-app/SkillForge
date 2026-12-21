import os
from uuid import uuid4

import pytest
from rq import Queue, SimpleWorker
from rq.job import JobStatus

from backend.app.db.models import (
    EvaluationRun,
    EvaluationTask,
    OptimizationRun,
    Project,
    SpecVersion,
)
from backend.app.db.session import SessionLocal
from backend.app.queues import redis_connection
from backend.app.services.queue_failure import handle_queue_failure
from backend.tests.database_guard import is_safe_test_database


def test_optimization_real_queue_lifecycle(monkeypatch):
    from backend.app.core.config import settings

    if os.getenv("BE22_REDIS_INTEGRATION") != "1":
        pytest.skip("BE22 integration is not enabled")

    assert is_safe_test_database(os.getenv("DATABASE_URL", ""))
    assert redis_connection.ping()

    monkeypatch.setattr(settings, "OPTIMIZATION_ENABLED", False)

    queue = Queue(
        f"be22-integration-{uuid4().hex}",
        connection=redis_connection,
    )

    db = SessionLocal()
    project_id = None
    spec_id = None
    task_id = None
    evaluation_id = None
    run_id = None
    job = None

    try:
        project = Project(name=f"BE22 Integration {uuid4()}")
        db.add(project)
        db.commit()
        project_id = project.id

        spec = SpecVersion(
            project_id=project_id,
            version_number=1,
            spec_data={},
        )

        task = EvaluationTask(
            name=f"BE22-{uuid4()}",
            task_type="code_generation",
            config={},
        )

        db.add_all([spec, task])
        db.commit()

        spec_id = spec.id
        task_id = task.id

        evaluation = EvaluationRun(
            task_id=task_id,
            spec_version_id=spec_id,
            platform="claude_code",
            status="completed",
            live=False,
            report_data={"status": "completed"},
        )

        db.add(evaluation)
        db.commit()
        evaluation_id = evaluation.id

        run = OptimizationRun(
            spec_version_id=spec_id,
            evaluation_run_id=evaluation_id,
            status="queued",
            config={"mode": "fake"},
        )

        db.add(run)
        db.commit()
        run_id = run.id

        assert run.status == "queued"

        job = queue.enqueue(
            "backend.app.optimization_worker.run_optimization_job",
            str(run_id),
            job_timeout=30,
            on_failure=handle_queue_failure,
            result_ttl=60,
            failure_ttl=60,
        )

        worker = SimpleWorker(
            [queue],
            connection=redis_connection,
        )

        worker.work(burst=True)

        job.refresh()
        db.expire_all()

        updated = db.get(OptimizationRun, run_id)

        assert job.get_status() == JobStatus.FAILED
        assert updated is not None
        assert updated.status == "failed"
        assert updated.started_at is not None
        assert updated.completed_at is not None
        assert updated.error_message
        assert updated.best_spec_version_id is None

    finally:
        db.rollback()

        if job is not None:
            job.delete()

        queue.delete()

        for model, row_id in (
            (OptimizationRun, run_id),
            (EvaluationRun, evaluation_id),
            (SpecVersion, spec_id),
            (EvaluationTask, task_id),
            (Project, project_id),
        ):
            if row_id is not None:
                db.query(model).filter(
                    model.id == row_id
                ).delete()

        db.commit()
        db.close()

def test_optimization_real_queue_success(monkeypatch, tmp_path):
    import asyncio
    import hashlib
    import json
    import runpy
    from copy import deepcopy
    from dataclasses import asdict
    from pathlib import Path

    from backend.app.compiler.compilers.claude_compiler import ClaudeCompiler
    from backend.app.core.config import settings
    from backend.app.pipeline import evaluation_adapter

    if os.getenv("BE22_REDIS_INTEGRATION") != "1":
        pytest.skip("BE22 integration is not enabled")

    ai_path = os.getenv("BE22_AI23_PATH")

    if not ai_path:
        pytest.skip("AI-23 integration path is not configured")

    assert is_safe_test_database(os.getenv("DATABASE_URL", ""))
    assert redis_connection.ping()

    from core.agents.spec_draft import as_cited_response
    from core.llm import FakeGateway, use_fake
    from core.pipeline import example_spec

    root = Path(ai_path) / "ai"

    harness_gateway = runpy.run_path(
        str(root / "tests/evaluation/test_harness.py")
    )["HarnessGateway"]

    original = example_spec("ai-engineer")
    original_data = deepcopy(original.model_dump(mode="json"))

    priorities = json.loads(
        (root / "examples/optimizer-priorities/priorities.json")
        .read_text(encoding="utf-8")
    )

    priorities["priorities"] = [
        priorities["priorities"][0]
    ]

    priorities_file = tmp_path / "priorities.json"

    priorities_file.write_text(
        json.dumps(priorities),
        encoding="utf-8",
    )

    monkeypatch.setattr(settings, "OPTIMIZATION_ENABLED", True)

    monkeypatch.setattr(
        settings,
        "OPTIMIZATION_PRIORITIES_FILE",
        str(priorities_file),
    )

    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", "fake")

    response = as_cited_response(deepcopy(original_data))

    response["procedures"][0]["steps"][0] = (
        "Define measurable evaluation criteria and acceptance "
        "thresholds before selecting a model."
    )

    optimizer_gateway = FakeGateway()
    optimizer_gateway.register("optimizer/revise", response)
    optimizer_gateway.register(
        "analysis/safety",
        {"verdict": "allow", "conditions": [], "rationale": "safe"},
    )

    benchmark_gateway = harness_gateway()

    class IntegrationGateway(FakeGateway):
        async def complete(self, prompt_id, *args, **kwargs):
            if prompt_id.startswith("evaluation/"):
                return await benchmark_gateway.complete(
                    prompt_id, *args, **kwargs
                )

            return await optimizer_gateway.complete(
                prompt_id, *args, **kwargs
            )

    gateway = IntegrationGateway()

    real_set_gateway = evaluation_adapter.set_gateway

    monkeypatch.setattr(
        evaluation_adapter,
        "set_gateway",
        lambda value: real_set_gateway(
            gateway if value is None else value
        ),
    )

    compiler = ClaudeCompiler()

    instructions = compiler.compile(
        original_data,
        descriptions=None,
    )["CLAUDE.md"]

    instructions_hash = hashlib.sha256(
        instructions.encode("utf-8")
    ).hexdigest()

    benchmark = evaluation_adapter.load_skill(
        evaluation_adapter.resolve_release_dir("1.0.0"),
        "ai-engineer",
    )

    with use_fake(benchmark_gateway):
        baseline, _ = asyncio.run(
            evaluation_adapter.run_benchmark(
                benchmark,
                instructions,
                live=False,
                concurrency=2,
            )
        )

    baseline_data = asdict(baseline)

    assert baseline_data["status"] == "completed"

    baseline_data["instructions_hash"] = instructions_hash

    queue = Queue(
        f"be22-success-{uuid4().hex}",
        connection=redis_connection,
    )

    db = SessionLocal()

    project_id = None
    spec_id = None
    task_id = None
    evaluation_id = None
    run_id = None
    job = None

    try:
        project = Project(name=f"BE22 Success {uuid4()}")

        db.add(project)
        db.commit()

        project_id = project.id

        spec = SpecVersion(
            project_id=project_id,
            version_number=1,
            spec_data=original_data,
        )

        task = EvaluationTask(
            name=f"BE22-Success-{uuid4()}",
            task_type="code_generation",
            dataset_version="1.0.0",
            config={
                "skill_name": "ai-engineer",
                "concurrency": 2,
            },
        )

        db.add_all([spec, task])
        db.commit()

        spec_id = spec.id
        task_id = task.id

        evaluation = EvaluationRun(
            task_id=task_id,
            spec_version_id=spec_id,
            platform="claude_code",
            status="completed",
            live=False,
            instructions_hash=instructions_hash,
            report_data=baseline_data,
            safety_conditions=[],
            screening_usage={
                "cost_usd": 0.0,
                "calls": 0,
            },
        )

        db.add(evaluation)
        db.commit()

        evaluation_id = evaluation.id

        from backend.app.db.models import User
        from backend.app.schemas.optimization import OptimizationRunCreate
        from backend.app.services.optimization_service import (
            validate_optimization_request,
        )

        admin = User(role="admin")

        validated = validate_optimization_request(
            db,
            OptimizationRunCreate(
                spec_version_id=spec_id,
                evaluation_run_id=evaluation_id,
            ),
            admin,
        )

        assert validated.id == evaluation_id
        print("BE22 BASELINE VALIDATION PASSED")

        run = OptimizationRun(
            spec_version_id=spec_id,
            evaluation_run_id=evaluation_id,
            status="queued",
            config={"mode": "fake"},
        )

        db.add(run)
        db.commit()

        run_id = run.id

        assert run.status == "queued"

        job = queue.enqueue(
            "backend.app.optimization_worker.run_optimization_job",
            str(run_id),
            job_timeout=120,
            on_failure=handle_queue_failure,
            result_ttl=60,
            failure_ttl=60,
        )

        worker = SimpleWorker(
            [queue],
            connection=redis_connection,
        )

        worker.work(burst=True)

        job.refresh()
        db.expire_all()

        updated = db.get(OptimizationRun, run_id)

        assert updated is not None

        print("RQ STATUS:", job.get_status())
        print("DB STATUS:", updated.status)
        print("ERROR:", updated.error_message)
        print("SUMMARY:", updated.summary)
        print("USAGE:", updated.usage)

        assert job.get_status() == JobStatus.FINISHED, job.exc_info
        assert updated.status == "completed"
        assert updated.started_at is not None
        assert updated.completed_at is not None
        assert updated.error_message is None
        assert updated.result_data is not None

        candidates = updated.result_data["candidates"]

        assert len(candidates) == 1

        candidate = candidates[0]

        assert candidate["spec_data"] != original_data

        # Deterministic Fake AI coverage.
        assert baseline_data["live"] is False
        assert candidate["report"]["live"] is False

        assert candidate["report"]["metrics"]["n"] == 8
        assert candidate["report"]["metrics"]["errors"] == {}
        assert candidate["report"]["metrics"]["with_skill"]["pass_rate"] == 1.0
        assert candidate["report"]["metrics"]["without_skill"]["pass_rate"] == 0.0

        assert candidate["comparison"]["criteria"]["skill_effect_delta"] == 0.0
        assert candidate["comparison"]["criteria"]["passed"] is False
        assert candidate["comparison"]["evidence_ready"] is False

        reason_codes = {
            reason["code"]
            for reason in candidate["comparison"]["reasons"]
        }

        assert "skill_effect_below_threshold" in reason_codes
        assert "benchmark_runs_not_live" in reason_codes

        for item in candidate["comparison"]["criteria"]["critical_items"]:
            assert item["non_regressed"] is True
            assert item["delta_passed_prompts"] == 0

        assert candidate["report"]["spend"]["spent_usd"] == 0.0
        assert candidate["report"]["spend"]["stopped_at_cap"] is False
        assert updated.usage["cost_usd"] == 0.0

        optimizer_prompts = [
            call.prompt_id for call in optimizer_gateway.calls
        ]

        assert optimizer_prompts.count("optimizer/revise") == 1
        assert optimizer_prompts.count("analysis/safety") == 1

        benchmark_prompts = [
            prompt_id for prompt_id, _ in benchmark_gateway.calls
        ]

        assert benchmark_prompts.count("evaluation/answer") == 32
        assert benchmark_prompts.count("evaluation/judge") == 32

        assert updated.summary["candidate_count"] == 1
        assert updated.summary["rejected_count"] == 0

        comparison_summary = updated.summary["comparisons"][0]

        assert comparison_summary["status"] == candidate["comparison"]["status"]
        assert comparison_summary["reasons"] == candidate["comparison"]["reasons"]
        assert comparison_summary["critical_items"] == (
            candidate["comparison"]["criteria"]["critical_items"]
        )

        assert candidate["report"]["status"] == "completed"
        assert candidate["report"]["metrics"]["completed"] == 8
        assert candidate["comparison"]["status"] == "baseline_retained"
        assert candidate["safety"]["verdict"] == "allow"
        assert candidate["status"] == "accepted"
        assert candidate["comparison"]["reasons"]
        assert candidate["comparison"]["criteria"]["critical_items"]
        assert run.summary["promotion_allowed"] is False

        assert updated.summary["decision"] == "baseline_retained"
        assert updated.summary["promotion_allowed"] is False
        assert updated.best_spec_version_id is None

        assert updated.usage["calls"] > 0

        saved_spec = db.get(SpecVersion, spec_id)

        assert saved_spec is not None
        assert saved_spec.spec_data == original_data

        from backend.app.schemas.evaluation import EvaluationRunResponse
        from backend.app.schemas.optimization import OptimizationRunResponse

        saved_evaluation = db.get(EvaluationRun, evaluation_id)
        assert saved_evaluation is not None

        evaluation_response = EvaluationRunResponse.model_validate(
            saved_evaluation
        )

        assert evaluation_response.report_data is not None
        assert evaluation_response.report_data.status == "completed"
        assert evaluation_response.report_data.metrics.completed == 8

        optimization_response = OptimizationRunResponse.model_validate(
            updated
        )

        assert optimization_response.status == "completed"
        assert optimization_response.result_data is not None
        assert optimization_response.summary is not None

        assert optimization_response.summary.mode == "fake"
        assert optimization_response.summary.promotion_allowed is False
        assert optimization_response.best_spec_version_id is None

        typed_candidate = optimization_response.result_data.candidates[0]

        assert typed_candidate.report.status == "completed"
        assert typed_candidate.comparison.status == "baseline_retained"

        evaluation_response.model_dump_json()
        optimization_response.model_dump_json()

        print("AI16 EVALUATION RESPONSE VALIDATED")
        print("AI23 OPTIMIZATION RESPONSE VALIDATED")
        print("JSON SERIALIZATION PASSED")
        print("BE22 REAL WORKER SUCCESS PASSED")

    finally:
        real_set_gateway(None)

        db.rollback()

        if job is not None:
            job.delete()

        queue.delete()

        for model, row_id in (
            (OptimizationRun, run_id),
            (EvaluationRun, evaluation_id),
            (SpecVersion, spec_id),
            (EvaluationTask, task_id),
            (Project, project_id),
        ):
            if row_id is not None:
                db.query(model).filter(
                    model.id == row_id
                ).delete()

        db.commit()
        db.close()