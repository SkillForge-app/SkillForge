from backend.tests.database_guard import is_safe_test_database

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import json
import os

import pytest

DATABASE_URL = os.environ.get("DATABASE_URL", "")

if not is_safe_test_database(DATABASE_URL):
    pytest.skip("Tests require skillforge_test database", allow_module_level=True)

from backend.app.db.models import (  # noqa: E402 - Import after database safety guard
    EvaluationArtifact,
    EvaluationRun,
    EvaluationScore,
    EvaluationTask,
    SpecVersion,
)


@dataclass
class FakeReport:
    status: str = "completed"
    metrics: dict = None

    def __post_init__(self):
        if self.metrics is None:
            self.metrics = {
                "quality": {
                    "accuracy": 0.95,
                    "coverage": 0.85,
                }
            }


@dataclass
class FakeTotals:
    cost_usd: float = 0.01
    calls: int = 1
    errors: int = 0
    input_tokens: int = 80
    output_tokens: int = 20


class FakeSession:
    def __init__(self, run, task, spec):
        self.run = run
        self.task = task
        self.spec = spec
        self.added = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False
        self.blocked = False

    def get(self, model, object_id):
        if model is EvaluationRun:
            return self.run if object_id == self.run.id else None
        if model is EvaluationTask:
            return self.task if object_id == self.task.id else None
        if model is SpecVersion:
            return self.spec if object_id == self.spec.id else None
        return None

    def execute(self, statement, params=None):
        sql = str(statement)

        if "pg_advisory_xact_lock" in sql:
            return SimpleNamespace()

        if "moderation_blocklist" in sql:
            return SimpleNamespace(
                scalar_one=lambda: self.blocked
            )

        raise AssertionError("Unexpected database query")

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


@pytest.fixture
def worker_setup(monkeypatch, tmp_path):
    import backend.app.benchmark_worker as worker

    run_id = uuid4()
    task_id = uuid4()
    spec_id = uuid4()

    run = SimpleNamespace(
        id=run_id,
        task_id=task_id,
        spec_version_id=spec_id,
        platform="claude_code",
        status="queued",
        live=False,
        config={},
        instructions_hash=None,
        report_data=None,
        usage=None,
        safety_conditions=[],
        screening_usage={
            "cost_usd": 0.02,
            "calls": 1,
            "errors": 0,
            "input_tokens": 100,
            "output_tokens": 20,
        },
        summary={},
        gates={},
        error_message=None,
        started_at=None,
        completed_at=None,
    )

    task = SimpleNamespace(
        id=task_id,
        config={},
        dataset_version="1.0.0",
    )

    spec = SimpleNamespace(
        id=spec_id,
        spec_data={"name": "test-skill"},
        descriptions={"claude": "Test AI description."},
        reference_files={"references/guide.md": "# Guide"},
    )

    db = FakeSession(run, task, spec)
    monkeypatch.setattr(worker, "SessionLocal", lambda: db)

    class FakeCompiler:
        def compile(self, spec_data, *, descriptions=None, reference_files=None):
            assert descriptions == spec.descriptions
            assert reference_files == spec.reference_files
            return {"CLAUDE.md": "# Test instructions"}

    schema = SimpleNamespace(instruction_file="CLAUDE.md")
    monkeypatch.setattr(
        worker,
        "COMPILERS",
        {"claude_code": (FakeCompiler, schema)},
    )

    release_dir = tmp_path / "release"
    release_dir.mkdir()

    monkeypatch.setattr(
        worker, "resolve_release_dir", lambda *args: release_dir
    )
    monkeypatch.setattr(
        worker, "backend_env_name", lambda: "TEST_AI_BACKEND"
    )
    monkeypatch.setattr(worker, "load_skill", lambda *args: object())

    async def fake_run_benchmark(*args, **kwargs):
        assert kwargs["live"] is run.live
        expected_backend = "litellm" if run.live else "fake"
        assert os.environ["TEST_AI_BACKEND"] == expected_backend
        return FakeReport(), []

    monkeypatch.setattr(worker, "run_benchmark", fake_run_benchmark)

    def fake_write_report(report, results, output_dir, reserved=False):
        Path(output_dir, "report.json").write_text(
            json.dumps({"status": report.status, "metrics": report.metrics}),
            encoding="utf-8",
        )
        Path(output_dir, "report.md").write_text(
            "# Benchmark report",
            encoding="utf-8",
        )
        Path(output_dir, "predictions.jsonl").write_text(
            '{"prediction": "test"}\n',
            encoding="utf-8",
        )

    monkeypatch.setattr(worker, "write_report", fake_write_report)

    @contextmanager
    def fake_skill_run(*args, **kwargs):
        yield SimpleNamespace(totals=FakeTotals())

    monkeypatch.setattr(worker, "skill_run", fake_skill_run)

    monkeypatch.setattr(
        worker, "get_ai_budget_limit", lambda: 5.0
    )

    gateway_resets = []

    def tracked_set_gateway(gateway):
        gateway_resets.append(gateway)

    monkeypatch.setattr(worker, "set_gateway", tracked_set_gateway)
    monkeypatch.setattr(worker.settings, "ARTIFACTS_DIR", str(tmp_path))

    return worker, db, run, run_id, gateway_resets


def test_worker_completes_run_and_saves_artifacts(worker_setup):
    worker, db, run, run_id, gateway_resets = worker_setup

    worker.run_benchmark_job(str(run_id))

    assert run.status == "completed"
    assert run.completed_at is not None
    assert run.instructions_hash


    assert run.report_data["report_sha256"]
    assert run.summary["ai18_decision"] == "needs_review"
    assert run.summary["calibration_status"] == "not_calibrated"

    scores = [item for item in db.added if isinstance(item, EvaluationScore)]
    assert len(scores) == 2
    assert {item.metric_name for item in scores} == {
        "quality.accuracy",
        "quality.coverage",
    }

    artifacts = [
        item for item in db.added
        if isinstance(item, EvaluationArtifact)
    ]
    assert {item.artifact_type for item in artifacts} == {"json", "md", "jsonl"}
    assert gateway_resets == [None, None]
    assert db.commits >= 2
    assert db.closed


def test_worker_selects_litellm_for_live_run(worker_setup, monkeypatch):
    worker, db, run, run_id, gateway_resets = worker_setup
    run.live = True
    monkeypatch.setattr(
        worker.settings, "EVALUATION_LIVE_ENABLED", True
    )
    monkeypatch.setenv("TEST_AI_BACKEND", "fake")

    worker.run_benchmark_job(str(run_id))

    assert run.status == "completed"
    assert os.environ["TEST_AI_BACKEND"] == "fake"
    assert gateway_resets == [None, None]
    assert db.closed


def test_worker_restores_gateway_environment_after_failure(
    worker_setup, monkeypatch
):
    worker, db, run, run_id, gateway_resets = worker_setup
    monkeypatch.setenv("TEST_AI_BACKEND", "previous")

    async def failing_benchmark(*args, **kwargs):
        assert os.environ["TEST_AI_BACKEND"] == "fake"
        raise RuntimeError("PRIVATE_PROVIDER_ERROR_TEST")

    monkeypatch.setattr(worker, "run_benchmark", failing_benchmark)
    worker.run_benchmark_job(str(run_id))

    assert run.status == "failed"
    assert run.error_message.startswith("worker_failure:")
    assert "PRIVATE_PROVIDER_ERROR_TEST" not in run.error_message
    assert os.environ["TEST_AI_BACKEND"] == "previous"
    assert gateway_resets == [None, None]
    assert db.closed


def test_worker_ignores_run_that_is_not_queued(worker_setup):
    worker, db, run, run_id, gateway_resets = worker_setup
    run.status = "completed"

    worker.run_benchmark_job(str(run_id))

    assert run.status == "completed"
    assert db.added == []
    assert db.commits == 0
    assert gateway_resets == []
    assert db.closed


def test_worker_marks_run_failed_when_platform_is_unsupported(worker_setup):
    worker, db, run, run_id, gateway_resets = worker_setup
    run.platform = "unsupported"

    worker.run_benchmark_job(str(run_id))

    assert run.status == "failed"
    assert run.error_message.startswith("worker_failure:")
    assert run.completed_at is not None
    assert db.rollbacks == 1
    assert gateway_resets == []
    assert db.closed


def test_worker_propagates_timeout(worker_setup, monkeypatch):
    from rq.timeouts import JobTimeoutException

    worker, db, run, run_id, gateway_resets = worker_setup

    monkeypatch.setenv("TEST_AI_BACKEND", "previous")

    async def timed_out_benchmark(*args, **kwargs):
        raise JobTimeoutException("Benchmark timed out")

    monkeypatch.setattr(
        worker,
        "run_benchmark",
        timed_out_benchmark,
    )

    with pytest.raises(JobTimeoutException):
        worker.run_benchmark_job(str(run_id))

    assert run.status == "running"
    assert db.rollbacks == 1
    assert db.closed
    assert os.environ["TEST_AI_BACKEND"] == "previous"
    assert gateway_resets == [None, None]


def test_benchmark_retries_transient_preparation_failure(
    worker_setup, monkeypatch
):
    from unittest.mock import Mock
    from backend.app.services import initialization_retry

    worker, db, run, run_id, gateway_resets = worker_setup

    monkeypatch.setattr(worker.settings, "JOB_MAX_ATTEMPTS", 3)
    monkeypatch.setattr(worker.settings, "JOB_RETRY_DELAY_SECONDS", 0)
    monkeypatch.setattr(worker.settings, "JOB_RETRY_MAX_DELAY_SECONDS", 0)

    loader = Mock(
        side_effect=[
            ConnectionError("Temporary connection failure"),
            object(),
        ]
    )

    monkeypatch.setattr(worker, "load_skill", loader)
    monkeypatch.setattr(initialization_retry.time, "sleep", Mock())

    worker.run_benchmark_job(str(run_id))

    assert loader.call_count == 2
    assert run.status == "completed"
    assert gateway_resets == [None, None]
    assert db.closed


def test_benchmark_fails_after_exhausting_retries(
    worker_setup, monkeypatch
):
    from unittest.mock import Mock
    from backend.app.services import initialization_retry

    worker, db, run, run_id, gateway_resets = worker_setup

    monkeypatch.setattr(worker.settings, "JOB_MAX_ATTEMPTS", 3)
    monkeypatch.setattr(worker.settings, "JOB_RETRY_DELAY_SECONDS", 0)
    monkeypatch.setattr(worker.settings, "JOB_RETRY_MAX_DELAY_SECONDS", 0)

    loader = Mock(
        side_effect=ConnectionError("Dataset unavailable")
    )

    monkeypatch.setattr(worker, "load_skill", loader)
    monkeypatch.setattr(initialization_retry.time, "sleep", Mock())

    worker.run_benchmark_job(str(run_id))

    assert loader.call_count == 3
    assert run.status == "failed"
    assert run.error_message.startswith("worker_failure:")
    assert "Dataset unavailable" not in run.error_message
    assert run.completed_at is not None
    assert db.rollbacks == 1
    assert gateway_resets == []
    assert db.closed


def test_benchmark_does_not_repeat_ai_execution(
    worker_setup, monkeypatch
):
    worker, db, run, run_id, gateway_resets = worker_setup

    calls = []

    async def failing_benchmark(*args, **kwargs):
        calls.append(1)
        raise ConnectionError("AI execution failed")

    monkeypatch.setattr(worker, "run_benchmark", failing_benchmark)

    worker.run_benchmark_job(str(run_id))

    assert len(calls) == 1
    assert run.status == "failed"
    assert run.completed_at is not None
    assert gateway_resets == [None, None]
    assert db.closed


@pytest.mark.parametrize(
    "config",
    [
        {"release_dir": "../private"},
        {"dataset_version": "../secret"},
        {"skill_name": "../../secret"},
        {"concurrency": 100},
        {"budget_usd": -10},
        {"budget_usd": float("inf")},
    ],
)
def test_worker_rejects_unsafe_configuration(
    worker_setup, monkeypatch, config
):
    from unittest.mock import Mock

    worker, db, run, run_id, gateway_resets = worker_setup

    run.config = config

    loader = Mock()
    benchmark = Mock()

    monkeypatch.setattr(worker, "load_skill", loader)
    monkeypatch.setattr(worker, "run_benchmark", benchmark)

    worker.run_benchmark_job(str(run_id))

    assert run.status == "failed"
    assert run.completed_at is not None
    assert db.rollbacks == 1
    assert db.closed

    loader.assert_not_called()
    benchmark.assert_not_called()


def test_worker_rejects_unsafe_stored_dataset_version(
    worker_setup, monkeypatch
):
    from unittest.mock import Mock

    worker, db, run, run_id, gateway_resets = worker_setup

    db.task.dataset_version = "../private"

    loader = Mock()

    monkeypatch.setattr(worker, "load_skill", loader)

    worker.run_benchmark_job(str(run_id))

    assert run.status == "failed"
    assert db.closed

    loader.assert_not_called()


@pytest.mark.parametrize(
    "config, expected_budget, expected_concurrency",
    [
        ({}, 0.5, 2),
        ({"budget_usd": 0.5}, 0.5, 2),
        ({"budget_usd": 5, "concurrency": 8}, 0.5, 8),
    ],
)
def test_worker_passes_bounded_execution_settings(
    worker_setup,
    monkeypatch,
    config,
    expected_budget,
    expected_concurrency,
):
    from unittest.mock import Mock

    worker, db, run, run_id, gateway_resets = worker_setup

    monkeypatch.setattr(
        worker.settings,
        "USER_SKILL_BUDGET_USD", 0.5,
    )

    run.config = config

    usage = Mock(wraps=worker.skill_run)
    monkeypatch.setattr(worker, "skill_run", usage)

    original_benchmark = worker.run_benchmark

    async def checked_benchmark(*args, **kwargs):
        assert kwargs["concurrency"] == expected_concurrency
        return await original_benchmark(*args, **kwargs)

    monkeypatch.setattr(
        worker,
        "run_benchmark",
        checked_benchmark,
    )

    worker.run_benchmark_job(str(run_id))

    assert run.status == "completed"
    assert db.closed

    usage.assert_called_once()

    assert (
        usage.call_args.kwargs["budget_usd"]
        == expected_budget
    )



def test_worker_respects_lower_ai_budget(worker_setup, monkeypatch):
    from unittest.mock import Mock

    worker, db, run, run_id, gateway_resets = worker_setup

    monkeypatch.setattr(
        worker.settings, "USER_SKILL_BUDGET_USD", 0.5
    )
    monkeypatch.setattr(
        worker, "get_ai_budget_limit", lambda: 0.2
    )

    usage = Mock(wraps=worker.skill_run)
    monkeypatch.setattr(worker, "skill_run", usage)

    run.config = {"budget_usd": 5}

    worker.run_benchmark_job(str(run_id))

    assert run.status == "completed"
    assert usage.call_args.kwargs["budget_usd"] == 0.2
    assert db.closed


def test_be14_worker_includes_screening_cost(
    worker_setup, monkeypatch
):
    from unittest.mock import Mock

    worker, db, run, run_id, _ = worker_setup

    monkeypatch.setattr(
        worker.settings,
        "USER_SKILL_BUDGET_USD",
        0.5,
    )

    usage = Mock(wraps=worker.skill_run)
    monkeypatch.setattr(worker, "skill_run", usage)

    worker.run_benchmark_job(str(run_id))

    assert run.status == "completed"

    usage.assert_called_once()

    assert usage.call_args.kwargs["spent_usd"] == 0.02
    assert usage.call_args.kwargs["budget_usd"] == 0.5

    assert run.usage["cost_usd"] == pytest.approx(0.03)
    assert run.usage["calls"] == 2
    assert run.usage["input_tokens"] == 180
    assert run.usage["output_tokens"] == 40


def test_be14_worker_rejects_exhausted_budget(
    worker_setup, monkeypatch
):
    from unittest.mock import Mock

    worker, db, run, run_id, _ = worker_setup

    monkeypatch.setattr(
        worker.settings,
        "USER_SKILL_BUDGET_USD",
        0.5,
    )

    run.screening_usage["cost_usd"] = 0.5

    benchmark = Mock()
    monkeypatch.setattr(worker, "run_benchmark", benchmark)

    worker.run_benchmark_job(str(run_id))

    assert run.status == "failed"
    benchmark.assert_not_called()

    assert run.usage["cost_usd"] == pytest.approx(0.5)


def test_be14_worker_rejects_missing_screening_usage(
    worker_setup, monkeypatch
):
    from unittest.mock import Mock

    worker, db, run, run_id, _ = worker_setup

    run.screening_usage = None

    benchmark = Mock()
    monkeypatch.setattr(worker, "run_benchmark", benchmark)

    worker.run_benchmark_job(str(run_id))

    assert run.status == "failed"
    benchmark.assert_not_called()


def test_be14_worker_preserves_cost_on_failure(
    worker_setup, monkeypatch
):
    worker, db, run, run_id, _ = worker_setup

    async def fail(*args, **kwargs):
        raise RuntimeError("Simulated execution failure")

    monkeypatch.setattr(worker, "run_benchmark", fail)

    worker.run_benchmark_job(str(run_id))

    assert run.status == "failed"
    assert run.usage["cost_usd"] == pytest.approx(0.03)


def test_be14_worker_rejects_takedown_before_compile(
    worker_setup, monkeypatch
):
    from unittest.mock import Mock

    worker, db, run, run_id, _ = worker_setup

    db.blocked = True

    compiler = Mock()
    benchmark = Mock()

    monkeypatch.setattr(
        worker,
        "COMPILERS",
        {
            "claude_code": (
                compiler,
                SimpleNamespace(instruction_file="CLAUDE.md"),
            )
        },
    )

    monkeypatch.setattr(worker, "run_benchmark", benchmark)

    worker.run_benchmark_job(str(run_id))

    assert run.status == "failed"
    compiler.assert_not_called()
    benchmark.assert_not_called()


def test_be14_worker_rejects_missing_clearance(
    worker_setup, monkeypatch
):
    from unittest.mock import Mock

    worker, db, run, run_id, _ = worker_setup

    run.safety_conditions = None

    compiler = Mock()

    monkeypatch.setattr(
        worker,
        "COMPILERS",
        {
            "claude_code": (
                compiler,
                SimpleNamespace(instruction_file="CLAUDE.md"),
            )
        },
    )

    worker.run_benchmark_job(str(run_id))

    assert run.status == "failed"
    compiler.assert_not_called()


def test_be14_exhausted_budget_prevents_all_preparation(
    worker_setup, monkeypatch, tmp_path
):
    from unittest.mock import Mock

    worker, db, run, run_id, _ = worker_setup

    monkeypatch.setattr(
        worker.settings,
        "USER_SKILL_BUDGET_USD",
        0.5,
    )

    run.screening_usage["cost_usd"] = 0.5

    compiler = Mock()
    loader = Mock()
    resolver = Mock()
    benchmark = Mock()

    monkeypatch.setattr(
        worker,
        "COMPILERS",
        {
            "claude_code": (
                compiler,
                SimpleNamespace(instruction_file="CLAUDE.md"),
            )
        },
    )

    monkeypatch.setattr(worker, "load_skill", loader)
    monkeypatch.setattr(worker, "resolve_release_dir", resolver)
    monkeypatch.setattr(worker, "run_benchmark", benchmark)

    worker.run_benchmark_job(str(run_id))

    assert run.status == "failed"
    assert run.usage["cost_usd"] == pytest.approx(0.5)

    compiler.assert_not_called()
    loader.assert_not_called()
    resolver.assert_not_called()
    benchmark.assert_not_called()

    assert not (tmp_path / "benchmark_runs").exists()


def test_be22_worker_rejects_disabled_live_run(
    worker_setup, monkeypatch
):
    from unittest.mock import Mock

    worker, db, run, run_id, gateway_resets = worker_setup

    run.live = True

    monkeypatch.setattr(
        worker.settings, "EVALUATION_LIVE_ENABLED", False
    )

    benchmark = Mock()
    loader = Mock()

    monkeypatch.setattr(worker, "run_benchmark", benchmark)
    monkeypatch.setattr(worker, "load_skill", loader)
    monkeypatch.setenv("TEST_AI_BACKEND", "fake")

    worker.run_benchmark_job(str(run_id))

    assert run.status == "failed"
    assert run.completed_at is not None
    assert run.started_at is None
    assert db.closed

    benchmark.assert_not_called()
    loader.assert_not_called()

    assert gateway_resets == []
    assert os.environ["TEST_AI_BACKEND"] == "fake"


@pytest.mark.parametrize("passed", [False, True])
def test_be22_worker_preserves_hybrid_calibration(
    worker_setup, monkeypatch, passed
):
    worker, db, run, run_id, _ = worker_setup

    @dataclass
    class HybridReport(FakeReport):
        calibration: dict = None

        def __post_init__(self):
            super().__post_init__()
            self.calibration = {
                "status": "hybrid_labels",
                "passed": passed,
            }

    async def hybrid_benchmark(*args, **kwargs):
        return HybridReport(), []

    monkeypatch.setattr(
        worker,
        "run_benchmark",
        hybrid_benchmark,
    )

    worker.run_benchmark_job(str(run_id))

    assert run.status == "completed"
    assert run.report_data["calibration"]["status"] == "hybrid_labels"

    assert run.summary["calibration_status"] == "hybrid_labels"
    assert run.gates["calibration_status"] == "hybrid_labels"

    assert run.summary["ai18_decision"] == "needs_review"
    assert run.gates["ai18_decision"] == "needs_review"

    scores = [
        item for item in db.added
        if isinstance(item, EvaluationScore)
    ]

    assert scores

    assert all(
        item.details["calibration_status"] == "hybrid_labels"
        for item in scores
    )

    assert db.closed