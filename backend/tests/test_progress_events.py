import asyncio

import pytest

from backend.app.services import progress_events


def collect(snapshots, cursor=0):
    iterator = iter(snapshots)

    async def connected():
        return False

    async def consume():
        return [
            event
            async for event in progress_events.stream_progress(
                lambda: next(iterator),
                connected,
                cursor,
            )
        ]

    return asyncio.run(consume())


def snapshot(status, progress):
    return {
        "status": status,
        "step": "design",
        "progress": progress,
    }


def test_progress_order(monkeypatch):
    monkeypatch.setattr(progress_events, "POLL_INTERVAL", 0)

    first = {"message": "Started"}
    second = {"message": "Finished"}

    events = collect([
        snapshot("running", [first]),
        snapshot("completed", [first, second]),
    ])

    progress = [
        event for event in events
        if "event: progress\n" in event
    ]

    assert len(progress) == 2
    assert progress[0].startswith("id: 1\n")
    assert progress[1].startswith("id: 2\n")
    assert "Started" in progress[0]
    assert "Finished" in progress[1]
    assert "event: done\n" in events[-1]


def test_resume_without_duplicates():
    events = collect([
        snapshot("completed", [
            {"message": "First"},
            {"message": "Second"},
        ]),
    ], cursor=1)

    progress = [
        event for event in events
        if "event: progress\n" in event
    ]

    assert len(progress) == 1
    assert progress[0].startswith("id: 2\n")


@pytest.mark.parametrize(
    "status",
    ["completed", "failed", "blocked", "retry_later", "needs_input"],
)
def test_stream_closes(status):
    events = collect([snapshot(status, [])])

    assert "event: status\n" in events[0]
    assert "event: done\n" in events[-1]


def test_invalid_cursor_resets():
    events = collect([
        snapshot("completed", [{"message": "First"}]),
    ], cursor=99)

    assert "event: reset\n" in events[0]
    assert events[1].startswith("id: 1\n")


def test_missing_run():
    events = collect([None])

    assert len(events) == 1
    assert "event: run_error\n" in events[0]


def test_disconnected_client():
    async def disconnected():
        return True

    def load():
        pytest.fail("Disconnected client must not query the database")

    async def consume():
        return [
            event
            async for event in progress_events.stream_progress(
                load,
                disconnected,
            )
        ]

    assert asyncio.run(consume()) == []


def test_sse_endpoint(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from uuid import uuid4

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.app.api.routes import design_runs

    run_id = uuid4()

    payload = {
        "status": "completed",
        "step": "design",
        "progress": [
            {"message": "Started"},
            {"message": "Finished"},
        ],
    }

    db = SimpleNamespace(
        get=lambda model, key: object() if key == run_id else None
    )

    monkeypatch.setattr(
        design_runs,
        "session_scope",
        lambda: nullcontext(db),
    )

    monkeypatch.setattr(
        design_runs,
        "_response",
        lambda db, run: SimpleNamespace(
            model_dump=lambda **kwargs: payload
        ),
    )

    app = FastAPI()
    app.include_router(design_runs.router)

    with TestClient(app) as client:
        url = f"/api/v1/design-runs/{run_id}/events"

        response = client.get(url)

        assert response.status_code == 200
        assert response.headers["content-type"].startswith(
            "text/event-stream"
        )
        assert response.headers["x-accel-buffering"] == "no"
        assert response.text.index("id: 1\n") < response.text.index("id: 2\n")
        assert "event: done\n" in response.text

        resumed = client.get(
            url,
            headers={"Last-Event-ID": "1"},
        )

        assert resumed.status_code == 200
        assert "id: 1\n" not in resumed.text
        assert "id: 2\n" in resumed.text

        invalid = client.get(
            url,
            headers={"Last-Event-ID": "-1"},
        )

        assert invalid.status_code == 400

        missing = client.get(
            f"/api/v1/design-runs/{uuid4()}/events"
        )

        assert missing.status_code == 404

        schema = client.get("/openapi.json").json()
        operation = schema["paths"][
            "/api/v1/design-runs/{run_id}/events"
        ]["get"]

        assert "text/event-stream" in operation[
            "responses"
        ]["200"]["content"]
