from datetime import datetime, timedelta, timezone

import pytest

from backend.app.services.retention_lifecycle import (
    takedown_retention_eligible,
)


@pytest.mark.parametrize(
    ("days", "appeal_open", "expected"),
    [
        (0, False, False),
        (29, False, False),
        (30, False, True),
        (31, False, True),
        (90, False, True),
        (30, True, False),
        (90, True, False),
        (30, None, False),
        (90, None, False),
        (-1, False, False),
    ],
)
def test_takedown_retention_policy(days, appeal_open, expected):
    now = datetime(2026, 12, 19, tzinfo=timezone.utc)

    assert takedown_retention_eligible(
        now - timedelta(days=days),
        appeal_open=appeal_open,
        now=now,
    ) is expected


def test_non_taken_down_skill_is_not_eligible():
    assert not takedown_retention_eligible(
        None,
        appeal_open=False,
        now=datetime.now(timezone.utc),
    )


def test_takedown_retention_exact_boundary():
    now = datetime(2026, 12, 19, tzinfo=timezone.utc)
    taken_down_at = now - timedelta(days=30)

    assert takedown_retention_eligible(
        taken_down_at,
        appeal_open=False,
        now=now,
    )

    assert not takedown_retention_eligible(
        taken_down_at,
        appeal_open=False,
        now=now - timedelta(microseconds=1),
    )


def test_naive_timestamp_is_not_eligible():
    assert not takedown_retention_eligible(
        datetime(2026, 10, 1),
        appeal_open=False,
        now=datetime.now(timezone.utc),
    )
