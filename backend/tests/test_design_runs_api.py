from backend.tests.database_guard import is_safe_test_database

import asyncio
import os
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, replace
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

# Only allow this test module to run against the dedicated test DB.
DATABASE_URL = os.environ.get("DATABASE_URL", "")

if not is_safe_test_database(DATABASE_URL):
    pytest.skip(
        "Tests require DATABASE_URL pointing to skillforge_test",
        allow_module_level=True,
    )

from backend.app.api.routes import design_runs as design_runs_route  # noqa: E402 - Import after database safety guard
from backend.app.api.routes.design_runs import pipeline_dependency  # noqa: E402 - Import after database safety guard
from backend.app.db.models import DesignRun  # noqa: E402 - Import after database safety guard
from backend.app.db.session import get_db  # noqa: E402 - Import after database safety guard
from backend.app.main import app  # noqa: E402 - Import after database safety guard
from backend.app.pipeline.outcome import StepOutcome  # noqa: E402 - Import after database safety guard
from backend.app.services import design_runs as design_runs_service  # noqa: E402 - Import after database safety guard
from backend.app.services.design_runs import get_session_factory  # noqa: E402 - Import after database safety guard
from backend.tests.pipeline_stubs import ScriptedPipeline, analyzed, ok, valid_spec  # noqa: E402 - Import after database safety guard
from backend.app.core.config import settings  # noqa: E402 - Import after database safety guard


engine = create_engine(DATABASE_URL, pool_pre_ping=True)


@pytest.fixture
def session():
    connection = engine.connect()
    transaction = connection.begin()
    db = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield db
    finally:
        db.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def make_client(session, monkeypatch, auth_headers_factory):
    """Build a test client and execute queued jobs synchronously."""

    monkeypatch.setattr(settings, "USER_REQUESTS_PER_MINUTE", 20)
    monkeypatch.setattr(settings, "USER_REQUESTS_PER_DAY", 100)

    def build(pipeline):
        def override_get_db():
            yield session

        def execute_queued_job(func, *args, **kwargs):
            def session_factory():
                return nullcontext(session)

            if func == "backend.app.services.design_runs.execute_start_job":
                asyncio.run(
                    design_runs_service.execute_start(
                        session_factory,
                        pipeline,
                        UUID(args[0]),
                    )
                )
                return None

            if func == "backend.app.services.design_runs.execute_answers_job":
                asyncio.run(
                    design_runs_service.execute_answers(
                        session_factory,
                        pipeline,
                        UUID(args[0]),
                        args[1],
                    )
                )
                return None

            raise AssertionError(f"Unexpected queued job: {func}")

        monkeypatch.setattr(
            design_runs_route.skills_queue,
            "enqueue",
            execute_queued_job,
        )

        app.dependency_overrides[get_db] = override_get_db
        monkeypatch.setattr(
            design_runs_route,
            "pipeline_dependency",
            lambda: pipeline,
        )
        app.dependency_overrides[pipeline_dependency] = lambda: pipeline
        app.dependency_overrides[get_session_factory] = (
            lambda: (lambda: nullcontext(session))
        )

        client = TestClient(app)
        client.headers.update(
            auth_headers_factory(session, role="user")
        )
        return client

    try:
        yield build
    finally:

        for key in (
            get_db,
            pipeline_dependency,
            get_session_factory,
        ):
            app.dependency_overrides.pop(key, None)


def create_project(client):
    response = client.post(
        "/api/v1/projects",
        json={
            "name": f"Design Run Test {uuid4()}",
            "description": "Design run API test",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def start_run(client, project_id, **extra):
    return client.post(
        "/api/v1/design-runs",
        json={
            "project_id": project_id,
            "request": "I need an AI engineer skill",
            **extra,
        },
    )


def happy_pipeline():
    return ScriptedPipeline(
        analyze=ok("analyze", analyzed(), usage={"calls": 2, "cost_usd": 0.01}),
        design=ok("design", valid_spec(), usage={"calls": 1, "cost_usd": 0.05}),
    )


def questions_pipeline():
    return ScriptedPipeline(
        analyze=StepOutcome(
            step="analyze",
            status="needs_input",
            value=analyzed(questions=True),
        ),
        clarify=ok("clarify", analyzed()),
        design=ok("design", valid_spec()),
    )


def test_a_run_designs_a_skill_and_stores_it_as_a_spec_version(make_client):
    client = make_client(happy_pipeline())
    project_id = create_project(client)

    response = start_run(client, project_id, targets=["claude", "codex"])

    assert response.status_code == 202, response.text
    run_id = response.json()["id"]

    # The test fixture executes the queued job synchronously.
    assert response.json()["status"] == "completed"

    run = client.get(f"/api/v1/design-runs/{run_id}").json()
    assert run["status"] == "completed"
    assert run["step"] == "design"
    assert run["version_number"] == 1
    assert run["completed_at"] is not None
    assert run["usage"]["calls"] == 3
    assert [event["stage"] for event in run["progress"]] == ["started", "done"]

    versions = client.get(f"/api/v1/projects/{project_id}/versions").json()
    assert [item["id"] for item in versions] == [run["spec_version_id"]]
    assert versions[0]["spec_data"]["skill"]["name"] == "ai-engineer"


def test_the_pipeline_gets_the_text_and_the_chosen_targets(make_client):
    pipeline = happy_pipeline()
    client = make_client(pipeline)

    start_run(client, create_project(client), targets=["claude", "claude", "codex"])

    assert pipeline.calls[0] == (
        "analyze",
        ("I need an AI engineer skill", ["claude", "codex"]),
    )


def test_a_second_run_creates_the_next_version(make_client):
    client = make_client(happy_pipeline())
    project_id = create_project(client)

    start_run(client, project_id)
    second = start_run(client, project_id).json()["id"]

    assert client.get(
        f"/api/v1/design-runs/{second}"
    ).json()["version_number"] == 2


def test_questions_are_shown_and_answers_finish_the_design(make_client):
    pipeline = questions_pipeline()
    client = make_client(pipeline)
    project_id = create_project(client)

    run_id = start_run(client, project_id).json()["id"]
    waiting = client.get(f"/api/v1/design-runs/{run_id}").json()

    assert waiting["status"] == "needs_input"
    assert [item["id"] for item in waiting["questions"]] == ["q1", "q2", "q3"]
    assert waiting["spec_version_id"] is None

    response = client.post(
        f"/api/v1/design-runs/{run_id}/answers",
        json={
            "answers": [
                {"question_id": "q1", "text": "Python"},
                {"question_id": "q2"},
            ]
        },
    )

    assert response.status_code == 202, response.text

    finished = client.get(f"/api/v1/design-runs/{run_id}").json()
    assert finished["status"] == "completed"
    assert finished["questions"] == []
    assert finished["version_number"] == 1
    assert pipeline.steps == ["analyze", "clarify", "design"]
    assert pipeline.calls[1][1][1] == [
        {"question_id": "q1", "text": "Python"},
        {"question_id": "q2", "text": None},
    ]


def test_answers_are_refused_unless_the_run_is_waiting_for_them(make_client):
    client = make_client(happy_pipeline())
    run_id = start_run(client, create_project(client)).json()["id"]

    response = client.post(
        f"/api/v1/design-runs/{run_id}/answers",
        json={"answers": []},
    )

    assert response.status_code == 409


def test_answers_to_questions_that_were_not_asked_are_refused(make_client):
    client = make_client(questions_pipeline())
    run_id = start_run(client, create_project(client)).json()["id"]

    response = client.post(
        f"/api/v1/design-runs/{run_id}/answers",
        json={"answers": [{"question_id": "q5", "text": "x"}]},
    )

    assert response.status_code == 422
    assert client.get(
        f"/api/v1/design-runs/{run_id}"
    ).json()["status"] == "needs_input"


def test_answers_cannot_be_sent_twice(make_client):
    client = make_client(questions_pipeline())
    run_id = start_run(client, create_project(client)).json()["id"]
    url = f"/api/v1/design-runs/{run_id}/answers"

    assert client.post(url, json={"answers": []}).status_code == 202
    assert client.post(url, json={"answers": []}).status_code == 409


def test_a_blocked_request_stores_nothing(make_client, session):
    pipeline = ScriptedPipeline(
        analyze=StepOutcome(
            step="analyze",
            status="blocked",
            user_message="We can't create this skill.",
            error_code="blocked.fraud_scams",
        )
    )
    client = make_client(pipeline)
    project_id = create_project(client)

    response = start_run(client, project_id)

    assert response.status_code == 422

    assert session.query(DesignRun).filter_by(
        project_id=UUID(project_id)
    ).count() == 0

    assert client.get(
        f"/api/v1/projects/{project_id}/versions"
    ).json() == []

    assert pipeline.steps == ["analyze"]


@pytest.mark.parametrize("status", ["retry_later", "failed"])
def test_provider_problems_are_reported_without_a_version(make_client, status):
    pipeline = ScriptedPipeline(
        analyze=ok("analyze", analyzed()),
        design=StepOutcome(
            step="design",
            status=status,
            user_message="Try again.",
            error_code="provider_unavailable",
        ),
    )
    client = make_client(pipeline)
    project_id = create_project(client)

    run_id = start_run(client, project_id).json()["id"]

    run = client.get(f"/api/v1/design-runs/{run_id}").json()
    assert run["status"] == status
    assert run["user_message"] == "Try again."
    assert client.get(f"/api/v1/projects/{project_id}/versions").json() == []


def test_a_spec_the_backend_rejects_is_not_stored(make_client):
    broken = valid_spec()
    broken["spec_version"] = "999"

    pipeline = ScriptedPipeline(
        analyze=ok("analyze", analyzed()),
        design=ok("design", broken),
    )
    client = make_client(pipeline)
    project_id = create_project(client)

    run_id = start_run(client, project_id).json()["id"]

    run = client.get(f"/api/v1/design-runs/{run_id}").json()
    assert run["status"] == "failed"
    assert run["error_code"] == "invalid_spec"
    assert run["issues"]
    assert client.get(f"/api/v1/projects/{project_id}/versions").json() == []


def test_a_crashing_pipeline_gives_a_failed_run_without_details(make_client):
    class Crashing(ScriptedPipeline):
        async def analyze(self, text, targets):
            raise RuntimeError("secret internal detail")

    client = make_client(Crashing())
    project_id = create_project(client)
    response = start_run(client, project_id)

    assert response.status_code == 503
    assert "secret internal detail" not in response.text

    assert client.get(
        f"/api/v1/projects/{project_id}/design-runs"
    ).json() == []


def test_worker_marks_run_failed_when_pipeline_initialization_fails(
    make_client, session, monkeypatch
):
    client = make_client(happy_pipeline())
    project_id = create_project(client)

    # Prevent the API from sending a real job to Redis.
    monkeypatch.setattr(
        design_runs_route.skills_queue,
        "enqueue",
        lambda *args, **kwargs: None,
    )

    response = start_run(client, project_id)
    assert response.status_code == 202, response.text

    run_id = response.json()["id"]
    run = session.get(DesignRun, UUID(run_id))

    assert run is not None
    assert run.status == "queued"

    # Use the test transaction when the worker updates the run.
    monkeypatch.setattr(
        design_runs_service,
        "session_scope",
        lambda: nullcontext(session),
    )

    def fail_pipeline():
        raise RuntimeError("Pipeline initialization failed")

    monkeypatch.setattr(
        design_runs_service,
        "get_pipeline",
        fail_pipeline,
    )

    design_runs_service.execute_start_job(run_id)

    session.refresh(run)

    assert run.status == "failed"
    assert run.error_code == "pipeline_initialization_failed"
    assert run.completed_at is not None
    assert "Pipeline initialization failed" not in run.user_message


def test_invalid_requests_and_unknown_ids(make_client):
    client = make_client(happy_pipeline())
    project_id = create_project(client)

    assert start_run(client, str(uuid4())).status_code == 404

    assert client.post(
        "/api/v1/design-runs",
        json={"project_id": project_id, "request": "   "},
    ).status_code == 422

    assert client.post(
        "/api/v1/design-runs",
        json={"project_id": project_id, "request": "x", "targets": ["bing"]},
    ).status_code == 422

    assert client.get(f"/api/v1/design-runs/{uuid4()}").status_code == 404
    assert client.get(f"/api/v1/projects/{uuid4()}/design-runs").status_code == 404


def test_list_design_runs_of_a_project(make_client):
    client = make_client(happy_pipeline())
    project_id = create_project(client)

    first = start_run(client, project_id).json()["id"]
    second = start_run(client, project_id).json()["id"]

    listing = client.get(f"/api/v1/projects/{project_id}/design-runs")

    assert listing.status_code == 200
    assert {item["id"] for item in listing.json()} == {first, second}


def test_a_completed_run_can_be_queued_for_compilation(
    make_client, monkeypatch
):
    monkeypatch.setattr(
        "backend.app.api.routes.runs.ensure_manual_spec_safe",
        lambda *args, **kwargs: {
            "conditions": [],
            "usage": {"cost_usd": 0.0, "calls": 0},
        },
    )

    client = make_client(happy_pipeline())
    project_id = create_project(client)

    run_id = start_run(client, project_id).json()["id"]
    finished = client.get(f"/api/v1/design-runs/{run_id}").json()

    response = client.post(
        "/api/v1/runs",
        json={
            "project_id": project_id,
            "spec_version_id": finished["spec_version_id"],
            "target_platform": "claude_code",
        },
    )

    assert response.status_code == 201, response.text
    assert response.json()["status"] == "pending"

def test_design_run_cross_user_authorization(
    make_client,
    session,
    auth_headers_factory,
):
    pipeline = questions_pipeline()
    client = make_client(pipeline)

    project_id = create_project(client)

    response = start_run(client, project_id)
    assert response.status_code == 202, response.text

    run_id = response.json()["id"]

    other_headers = auth_headers_factory(
        session,
        role="user",
    )

    response = client.get(
        f"/api/v1/design-runs/{run_id}",
        headers=other_headers,
    )

    assert response.status_code == 404

    response = client.post(
        f"/api/v1/design-runs/{run_id}/answers",
        headers=other_headers,
        json={
            "answers": [
                {"question_id": "q1", "text": "Unauthorized"}
            ]
        },
    )

    assert response.status_code == 404

    response = client.post(
        "/api/v1/design-runs",
        headers=other_headers,
        json={
            "project_id": project_id,
            "request": "Unauthorized request",
        },
    )

    assert response.status_code == 404

    response = client.get(
        f"/api/v1/design-runs/{run_id}/events",
        headers=other_headers,
    )

    assert response.status_code == 404

    response = client.get(
        f"/api/v1/design-runs/{run_id}"
    )

    assert response.status_code == 200
    assert response.json()["status"] == "needs_input"

    assert pipeline.steps == ["analyze"]



def test_design_run_rate_limit(make_client, monkeypatch):
    pipeline = happy_pipeline()
    client = make_client(pipeline)

    monkeypatch.setattr(settings, "USER_REQUESTS_PER_MINUTE", 1)

    project_id = create_project(client)

    assert start_run(client, project_id).status_code == 202

    response = start_run(client, project_id)

    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0
    assert pipeline.steps == ["analyze", "design"]


def test_design_answers_rate_limit(make_client, monkeypatch):
    pipeline = questions_pipeline()
    client = make_client(pipeline)

    monkeypatch.setattr(settings, "USER_REQUESTS_PER_MINUTE", 1)

    project_id = create_project(client)
    run_id = start_run(client, project_id).json()["id"]

    response = client.post(
        f"/api/v1/design-runs/{run_id}/answers",
        json={"answers": []},
    )

    assert response.status_code == 429
    assert pipeline.steps == ["analyze"]

    stored = client.get(f"/api/v1/design-runs/{run_id}")

    assert stored.json()["status"] == "needs_input"



@pytest.mark.parametrize("operation", ["start", "answers"])
@pytest.mark.parametrize(
    ("enabled", "pipeline_mode", "expected"),
    [
        ("1", "fake", 202),
        ("1", "real", 503),
        ("0", "fake", 503),
    ],
)
def test_load_test_api_queue_safety(
    make_client, monkeypatch, operation,
    enabled, pipeline_mode, expected,
):
    from unittest.mock import Mock

    monkeypatch.delenv("SKILLFORGE_LOAD_TEST", raising=False)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("SKILLFORGE_PIPELINE", "fake")
    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", "fake")

    pipeline = (
        happy_pipeline()
        if operation == "start"
        else questions_pipeline()
    )

    client = make_client(pipeline)
    project_id = create_project(client)

    if operation == "answers":
        initial = start_run(client, project_id)
        assert initial.status_code == 202
        assert initial.json()["status"] == "needs_input"
        run_id = initial.json()["id"]

    enqueue = Mock()

    monkeypatch.setattr(
        design_runs_route.skills_queue,
        "enqueue",
        enqueue,
    )

    monkeypatch.setenv("SKILLFORGE_LOAD_TEST", enabled)
    monkeypatch.setenv("SKILLFORGE_PIPELINE", pipeline_mode)

    headers = {"X-SkillForge-Load-Test": "1"}

    if operation == "start":
        response = client.post(
            "/api/v1/design-runs",
            headers=headers,
            json={
                "project_id": project_id,
                "request": "Create a Python assistant",
                "targets": ["claude"],
            },
        )
    else:
        response = client.post(
            f"/api/v1/design-runs/{run_id}/answers",
            headers=headers,
            json={"answers": []},
        )

    assert response.status_code == expected, response.text

    if expected == 202:
        enqueue.assert_called_once()
        metadata = enqueue.call_args.kwargs["meta"]
        assert metadata["load_test"] is True
        assert "trace_context" in metadata
    else:
        enqueue.assert_not_called()

        if operation == "answers":
            stored = client.get(
                f"/api/v1/design-runs/{run_id}"
            )
            assert stored.json()["status"] == "needs_input"
        else:
            stored = client.get(
                f"/api/v1/projects/{project_id}/design-runs"
            )
            assert stored.status_code == 200
            assert stored.json() == []


@pytest.fixture(autouse=True)
def be14_pipeline_safety_context(monkeypatch):
    @dataclass
    class Totals:
        calls: int = 0
        input_tokens: int = 0
        output_tokens: int = 0
        cost_usd: float = 0.0

    @contextmanager
    def budget_context(self, skill_id=None, spent_usd=0):
        previous = getattr(self, "_test_budget", None)

        context = SimpleNamespace(
            totals=Totals(),
            exhausted=False,
        )

        self._test_budget = context

        try:
            yield context
        finally:
            self._test_budget = previous

    def screened(self, outcome, request):
        context = getattr(self, "_test_budget", None)

        if context is not None:
            context.totals = Totals(
                **{
                    key: outcome.usage.get(key, 0)
                    for key in Totals.__dataclass_fields__
                }
            )

        if outcome.status not in ("ok", "needs_input"):
            return outcome

        value = dict(outcome.value or {})
        value["request"] = request.strip()
        value["safety"] = {
            "conditions": [],
            "prompt_version": 1,
        }

        return replace(outcome, value=value)

    original_analyze = ScriptedPipeline.analyze
    original_clarify = ScriptedPipeline.clarify

    async def analyze(self, text, targets):
        outcome = await original_analyze(self, text, targets)
        return screened(self, outcome, text)

    async def clarify(self, analyzed_request, answers):
        outcome = await original_clarify(
            self, analyzed_request, answers
        )

        return screened(
            self, outcome, analyzed_request["request"]
        )

    monkeypatch.setattr(
        ScriptedPipeline, "budget_context",
        budget_context, raising=False
    )

    monkeypatch.setattr(
        ScriptedPipeline, "analyze", analyze
    )

    monkeypatch.setattr(
        ScriptedPipeline, "clarify", clarify
    )


# P0-1 (B-01, B-02): blocked requests are machine-readable and recorded.


def _blocked(step, category, usage):
    return StepOutcome(
        step=step,
        status="blocked",
        user_message="We can't create this skill.",
        error_code=f"blocked.{category}",
        usage=usage,
    )


def _block_rows(session, project_id):
    from backend.app.db.models import SafetyBlockLog

    session.expire_all()
    return session.query(SafetyBlockLog).filter_by(
        project_id=UUID(project_id)
    ).all()


def test_a_blocked_create_is_machine_readable_and_audited(
    make_client, session
):
    from backend.app.db.models import Project

    pipeline = ScriptedPipeline(
        analyze=_blocked(
            "analyze",
            "fraud_scams",
            {
                "calls": 1,
                "input_tokens": 120,
                "output_tokens": 30,
                "cost_usd": 0.004,
            },
        )
    )
    client = make_client(pipeline)
    project_id = create_project(client)

    response = start_run(client, project_id)

    assert response.status_code == 422
    assert response.json() == {
        "detail": "We can't create this skill.",
        "error_code": "request_blocked",
        "category": "fraud_scams",
    }

    rows = _block_rows(session, project_id)
    assert len(rows) == 1

    row = rows[0]
    project = session.get(Project, UUID(project_id))
    assert project is not None
    assert row.user_id == project.owner_id
    assert row.design_run_id is None
    assert row.stage == "analyze"
    assert row.error_code == "request_blocked"
    assert row.category == "fraud_scams"
    assert (row.calls, row.input_tokens, row.output_tokens) == (1, 120, 30)
    assert row.cost_usd == pytest.approx(0.004)
    assert row.created_at is not None

    assert session.query(DesignRun).filter_by(
        project_id=UUID(project_id)
    ).count() == 0


def test_blocked_answers_are_machine_readable_and_audited(
    make_client, session
):
    pipeline = ScriptedPipeline(
        analyze=StepOutcome(
            step="analyze",
            status="needs_input",
            value=analyzed(questions=True),
            usage={"calls": 1, "cost_usd": 0.01},
        ),
        clarify=_blocked(
            "clarify",
            "weapons",
            {
                "calls": 1,
                "input_tokens": 50,
                "output_tokens": 10,
                "cost_usd": 0.003,
            },
        ),
    )
    client = make_client(pipeline)
    project_id = create_project(client)

    started = start_run(client, project_id)
    assert started.status_code == 202, started.text
    run_id = started.json()["id"]

    response = client.post(
        f"/api/v1/design-runs/{run_id}/answers",
        json={"answers": [{"question_id": "q1", "text": "Python"}]},
    )

    assert response.status_code == 422
    assert response.json() == {
        "detail": "We can't create this skill.",
        "error_code": "request_blocked",
        "category": "weapons",
    }

    rows = _block_rows(session, project_id)
    assert len(rows) == 1
    assert rows[0].stage == "clarify"
    assert rows[0].design_run_id == UUID(run_id)
    assert rows[0].category == "weapons"
    assert rows[0].cost_usd == pytest.approx(0.003)

    run = session.get(DesignRun, UUID(run_id))
    assert run is not None
    assert run.status == "needs_input"
    assert run.usage["calls"] == 2
    assert run.usage["cost_usd"] == pytest.approx(0.013)


def test_an_invalid_request_is_not_a_safety_block(make_client, session):
    pipeline = ScriptedPipeline(
        analyze=StepOutcome(
            step="analyze",
            status="failed",
            error_code="invalid_request",
            user_message="Please describe the skill you want.",
        )
    )
    client = make_client(pipeline)
    project_id = create_project(client)

    response = start_run(client, project_id)

    assert response.status_code == 422
    assert response.json() == {
        "detail": "Please describe the skill you want.",
    }
    assert _block_rows(session, project_id) == []
