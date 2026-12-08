"""BE-14: External append-only moderation ledger."""

from typing import Any

from backend.app.schemas.moderation_ledger import TakedownLedgerEvent
from backend.app.services.package_storage import PackageStorage


LEDGER_BUCKET = "skillforge-ledger"


class LedgerStorage:
    def __init__(self, client: Any) -> None:
        self.client = client

    @classmethod
    def from_env(cls) -> "LedgerStorage":
        return cls(PackageStorage.from_env().client)

    def append(self, event: TakedownLedgerEvent) -> str:
        key = (
            f"ledger/{event.created_at:%Y/%m}/"
            f"{event.event_id}.json"
        )

        self.client.put_object(
            Bucket=LEDGER_BUCKET,
            Key=key,
            Body=event.model_dump_json().encode("utf-8"),
            ContentType="application/json",
            IfNoneMatch="*",
        )

        return key
