from datetime import datetime, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend.app.schemas.moderation_ledger import (
    TakedownLedgerEvent,
)


def event_data():
    return {
        "schema_version": 1,
        "event_id": uuid4(),
        "action": "takedown",
        "skill_id": uuid4(),
        "spec_fingerprints": ["a" * 64],
        "package_checksums": ["b" * 64],
        "admin_id": uuid4(),
        "reason": "Policy violation",
        "created_at": datetime.now(timezone.utc),
    }


def test_ledger_json_roundtrip():
    event = TakedownLedgerEvent.model_validate(
        event_data()
    )

    line = event.model_dump_json()

    assert "\n" not in line

    restored = TakedownLedgerEvent.model_validate_json(
        line
    )

    assert restored == event


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", 2),
        ("action", "restore"),
        ("skill_id", "../invalid"),
        ("event_id", "invalid"),
        ("admin_id", "invalid"),
        ("reason", " "),
        ("reason", "x" * 1001),
        ("spec_fingerprints", ["invalid"]),
        ("spec_fingerprints", ["a" * 63]),
        ("spec_fingerprints", ["A" * 64]),
        ("spec_fingerprints", ["a" * 64] * 2),
        ("package_checksums", ["../package.zip"]),
        ("package_checksums", ["b" * 64] * 2),
        ("created_at", "2026-12-08T12:00:00"),
        ("created_at", "2026-12-08T12:00:00+02:00"),
    ],
)
def test_invalid_event_rejected(field, value):
    data = event_data()
    data[field] = value

    with pytest.raises(ValidationError):
        TakedownLedgerEvent.model_validate(data)


def test_unknown_fields_rejected():
    data = event_data()
    data["unexpected"] = True

    with pytest.raises(ValidationError):
        TakedownLedgerEvent.model_validate(data)


def test_empty_package_list_allowed():
    data = event_data()
    data["package_checksums"] = []

    event = TakedownLedgerEvent.model_validate(data)

    assert event.package_checksums == ()


def test_hashes_have_deterministic_order():
    data = event_data()
    data["spec_fingerprints"] = [
        "b" * 64,
        "a" * 64,
    ]

    event = TakedownLedgerEvent.model_validate(data)

    assert event.spec_fingerprints == (
        "a" * 64,
        "b" * 64,
    )


def test_export_empty_ledger(monkeypatch):
    from io import StringIO
    from unittest.mock import Mock

    from backend.app.services import moderation_ledger

    monkeypatch.setattr(
        moderation_ledger,
        "iter_takedown_events",
        lambda db: iter(()),
    )

    destination = StringIO()

    assert moderation_ledger.export_takedown_ledger(
        Mock(), destination
    ) == 0

    assert destination.getvalue() == ""


def test_export_multiple_events(monkeypatch):
    from io import StringIO
    from unittest.mock import Mock

    from backend.app.services import moderation_ledger

    events = [
        TakedownLedgerEvent.model_validate(event_data()),
        TakedownLedgerEvent.model_validate(event_data()),
    ]

    monkeypatch.setattr(
        moderation_ledger,
        "iter_takedown_events",
        lambda db: iter(events),
    )

    destination = StringIO()

    count = moderation_ledger.export_takedown_ledger(
        Mock(), destination
    )

    assert count == 2

    lines = destination.getvalue().splitlines()

    assert len(lines) == 2

    assert [
        TakedownLedgerEvent.model_validate_json(line)
        for line in lines
    ] == events


def test_export_failure_is_not_silenced(monkeypatch):
    from unittest.mock import Mock

    from backend.app.services import moderation_ledger

    event = TakedownLedgerEvent.model_validate(
        event_data()
    )

    monkeypatch.setattr(
        moderation_ledger,
        "iter_takedown_events",
        lambda db: iter([event]),
    )

    destination = Mock()
    destination.write.side_effect = OSError(
        "Storage unavailable"
    )

    with pytest.raises(OSError):
        moderation_ledger.export_takedown_ledger(
            Mock(), destination
        )
