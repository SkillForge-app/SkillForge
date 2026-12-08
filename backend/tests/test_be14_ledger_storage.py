from datetime import datetime, timezone
from unittest.mock import Mock
from uuid import uuid4

import pytest

from backend.app.schemas.moderation_ledger import TakedownLedgerEvent
from backend.app.services.moderation_ledger_storage import LedgerStorage


def make_event():
    return TakedownLedgerEvent(
        event_id=uuid4(),
        skill_id=uuid4(),
        admin_id=uuid4(),
        reason="Policy violation",
        created_at=datetime(2026, 12, 8, tzinfo=timezone.utc),
        spec_fingerprints=("a" * 64,),
        package_checksums=("b" * 64,),
    )


def test_append_only_object():
    client = Mock()
    event = make_event()

    key = LedgerStorage(client).append(event)

    assert key == f"ledger/2026/12/{event.event_id}.json"

    client.put_object.assert_called_once_with(
        Bucket="skillforge-ledger",
        Key=key,
        Body=event.model_dump_json().encode("utf-8"),
        ContentType="application/json",
        IfNoneMatch="*",
    )

    client.delete_object.assert_not_called()


def test_storage_failure_propagates():
    client = Mock()
    client.put_object.side_effect = OSError("Unavailable")

    with pytest.raises(OSError):
        LedgerStorage(client).append(make_event())

    assert client.put_object.call_count == 1
    client.delete_object.assert_not_called()
