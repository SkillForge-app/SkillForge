"""Shared paths and helpers for the AI-24 (contract A5) tests. Fake data only, no network."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.feedback import RatingEvent, RequestLink, load_events, load_requests

AI_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = AI_ROOT / "tests" / "fixtures" / "feedback"
RATINGS = FIXTURES / "ratings.jsonl"
REQUESTS = FIXTURES / "requests.jsonl"
EXAMPLE = AI_ROOT / "examples" / "optimizer-priorities" / "priorities.json"
AS_OF = datetime(2026, 11, 30, tzinfo=UTC)
AS_OF_TEXT = "2026-11-30T00:00:00Z"


def fixture() -> tuple[list[RatingEvent], list[RequestLink]]:
    return load_events(RATINGS), load_requests(REQUESTS)


def event_id(n: int) -> str:
    return f"e0000000-0000-4000-8000-{n:012d}"


def replace_event(events: list[RatingEvent], n: int, **properties: Any) -> list[RatingEvent]:
    """Copy of `events` where every copy of event `n` has new properties (e.g. rating=5)."""
    out = []
    for e in events:
        if str(e.event_id) == event_id(n):
            props = e.properties.model_copy(update=properties)
            e = e.model_copy(update={"properties": props})
        out.append(e)
    return out


def event_json(**changes: Any) -> dict[str, Any]:
    """A valid skill_rated event as JSON data, with top-level changes."""
    data: dict[str, Any] = {
        "event_id": "e0000000-0000-4000-8000-000000000777",
        "event_name": "skill_rated",
        "schema_version": 1,
        "occurred_at": "2026-11-20T10:00:00Z",
        "producer": "frontend",
        "source": "api",
        "platform": "claude_code",
        "actor_key": None,
        "properties": {"request_id": "a0000000-0000-4000-8000-000000000001", "rating": 3},
    }
    data.update(changes)
    return data
