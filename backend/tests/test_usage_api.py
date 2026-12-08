from backend.tests.test_skill_requests_api import setup as setup
import pytest

from backend.app.core.config import settings
from backend.app.core.auth_dependencies import get_current_user
from backend.app.main import app
from backend.app.pipeline.outcome import StepOutcome
from backend.app.services.usage_limits import quota_keys, redis_connection
from backend.tests.test_skill_requests_api import BASE, create_request


@pytest.fixture
def limited(setup, monkeypatch):
    monkeypatch.setattr(settings, "USER_REQUESTS_PER_MINUTE", 1)
    monkeypatch.setattr(settings, "USER_REQUESTS_PER_DAY", 10)

    _, _, owner, other, _ = setup
    keys = (*quota_keys(owner.id), *quota_keys(other.id))

    redis_connection.delete(*keys)

    try:
        yield setup
    finally:
        redis_connection.delete(*keys)


def test_api_rate_limit(limited):
    client, _, _, _, pipeline = limited
    create_request(client)

    response = client.post(
        BASE, json={"request": "Another Python assistant"}
    )

    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0
    assert pipeline.steps == ["analyze"]


def test_read_does_not_consume_quota(limited):
    client, _, _, _, pipeline = limited
    data = create_request(client)

    for _ in range(3):
        assert client.get(f"{BASE}/{data['id']}").status_code == 200

    assert pipeline.steps == ["analyze"]


def test_api_user_isolation(limited):
    client, _, _, other, pipeline = limited

    create_request(client)

    app.dependency_overrides[get_current_user] = lambda: other

    create_request(client)

    assert pipeline.steps == ["analyze", "analyze"]


def test_answers_share_user_quota(limited):
    client, _, _, _, pipeline = limited
    data = create_request(client)

    response = client.post(
        f"{BASE}/{data['id']}/answers",
        json={"answers": [{"question_id": "q1", "text": "Python"}]},
    )

    assert response.status_code == 429
    assert pipeline.steps == ["analyze"]

    stored = client.get(f"{BASE}/{data['id']}")
    assert stored.json()["status"] == "needs_input"


def test_budget_exceeded_error(limited):
    client, _, _, _, pipeline = limited

    pipeline.outcomes["analyze"] = StepOutcome(
        step="analyze",
        status="failed",
        error_code="budget_exceeded",
        user_message="Skill budget exceeded.",
    )

    response = client.post(
        BASE, json={"request": "Python assistant"}
    )

    assert response.status_code == 429
    assert "budget" in response.json()["detail"].lower()


def test_cumulative_budget(limited, monkeypatch):
    client, _, _, _, pipeline = limited

    monkeypatch.setattr(settings, "USER_REQUESTS_PER_MINUTE", 10)
    monkeypatch.setattr(settings, "USER_SKILL_BUDGET_USD", 0.50)

    pipeline.outcomes["analyze"].usage["cost_usd"] = 0.50

    data = create_request(client)

    response = client.post(
        f"{BASE}/{data['id']}/answers",
        json={"answers": [{"question_id": "q1", "text": "Python"}]},
    )

    assert response.status_code == 429
    assert "budget" in response.json()["detail"].lower()
    assert pipeline.steps == ["analyze"]


def test_failed_clarification_cost_is_saved(limited, monkeypatch):
    from uuid import UUID
    from backend.app.db.models import SkillRequest

    client, db, _, _, pipeline = limited

    monkeypatch.setattr(settings, "USER_REQUESTS_PER_MINUTE", 10)
    monkeypatch.setattr(settings, "USER_SKILL_BUDGET_USD", 0.50)

    pipeline.outcomes["analyze"].usage["cost_usd"] = 0.30

    data = create_request(client)

    pipeline.outcomes["clarify"] = StepOutcome(
        step="clarify",
        status="failed",
        error_code="budget_exceeded",
        usage={"cost_usd": 0.20},
    )

    url = f"{BASE}/{data['id']}/answers"
    payload = {
        "answers": [{"question_id": "q1", "text": "Python"}]
    }

    assert client.post(url, json=payload).status_code == 429

    db.expire_all()
    item = db.get(SkillRequest, UUID(data["id"]))

    assert item is not None
    assert item.cost_usd == pytest.approx(0.50)

    assert client.post(url, json=payload).status_code == 429
    assert pipeline.steps == ["analyze", "clarify"]
