import json
import logging

import pytest

from backend.app.core.structured_logging import StructuredFormatter


def make_payload(platform):
    record = logging.LogRecord(
        name="skillforge.backend",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="private message",
        args=(),
        exc_info=None,
    )

    record.event_name = "job_execution"
    record.event_fields = {
        "platform": platform,
        "job_type": "design",
        "status": "completed",
        "duration_seconds": 1.5,
        "actor_key": "PRIVATE_ACTOR",
        "prompt": "PRIVATE_PROMPT",
    }

    return json.loads(StructuredFormatter().format(record))


@pytest.mark.parametrize(
    "platform",
    ["claude_code", "codex", "multi", "unknown"],
)
def test_allowed_platform_is_logged(platform):
    payload = make_payload(platform)

    assert payload["record"]["platform"] == platform
    assert payload["record_type"] == "BackendJobExecution"


@pytest.mark.parametrize(
    "platform",
    ["PRIVATE_PLATFORM", "", None, 123, ["codex"]],
)
def test_invalid_platform_is_not_logged(platform):
    payload = make_payload(platform)

    assert "platform" not in payload["record"]
    assert "PRIVATE_PLATFORM" not in json.dumps(payload)


def test_private_fields_are_not_logged():
    payload = make_payload("codex")
    serialized = json.dumps(payload)

    assert "PRIVATE_ACTOR" not in serialized
    assert "PRIVATE_PROMPT" not in serialized
    assert "private message" not in serialized
    assert "actor_key" not in payload["record"]
    assert "prompt" not in payload["record"]
