"""BE-14: Export administrative takedowns for external retention."""

from collections.abc import Iterator
from datetime import timezone
from typing import TextIO
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.schemas.moderation_ledger import (
    TakedownLedgerEvent,
)
from backend.app.services.moderation_blocklist import (
    fingerprint_spec,
    lock_moderation_transaction,
)


def iter_takedown_events(
    db: Session,
) -> Iterator[TakedownLedgerEvent]:
    """Read a consistent snapshot of recorded takedowns."""

    lock_moderation_transaction(db)

    rows = db.execute(
        text("""
            SELECT
                id AS event_id,
                skill_id,
                admin_id,
                action,
                reason,
                created_at
            FROM moderation_audit_log
            WHERE action = 'takedown'
            ORDER BY created_at, id
        """)
    ).mappings().all()

    for row in rows:
        params = {"skill_id": row["skill_id"]}

        fingerprints = set(
            db.execute(
                text("""
                    SELECT fingerprint
                    FROM moderation_blocklist
                    WHERE skill_id = :skill_id
                """),
                params,
            ).scalars().all()
        )

        # Include historical versions even if their hash
        # was already blocked under another skill identity.
        specs = db.execute(
            text("""
                SELECT spec_data
                FROM skill_versions
                WHERE skill_id = :skill_id
            """),
            params,
        ).scalars().all()

        fingerprints.update(
            fingerprint_spec(spec) for spec in specs
        )

        checksums = db.execute(
            text("""
                SELECT checksum
                FROM moderation_package_blocklist
                WHERE skill_id = :skill_id

                UNION

                SELECT p.checksum
                FROM packages p
                JOIN skill_versions v
                    ON v.id = p.skill_version_id
                WHERE v.skill_id = :skill_id
            """),
            params,
        ).scalars().all()

        yield TakedownLedgerEvent(
            event_id=row["event_id"],
            skill_id=row["skill_id"],
            admin_id=row["admin_id"],
            action=row["action"],
            reason=row["reason"],
            created_at=row["created_at"].astimezone(timezone.utc),
            spec_fingerprints=tuple(sorted(fingerprints)),
            package_checksums=tuple(sorted(set(checksums))),
        )


def export_takedown_ledger(
    db: Session,
    destination: TextIO,
) -> int:
    """Write JSONL to a caller-managed destination."""

    count = 0

    for event in iter_takedown_events(db):
        destination.write(event.model_dump_json())
        destination.write("\n")
        count += 1

    destination.flush()

    return count



def replay_takedown_ledger(
    db: Session,
    source: TextIO,
) -> int:
    """Replay a trusted external ledger before reopening the registry."""

    events: dict[UUID, TakedownLedgerEvent] = {}

    for line in source:
        if not line.strip():
            continue

        event = TakedownLedgerEvent.model_validate_json(line)
        previous = events.get(event.event_id)

        if previous is not None and previous != event:
            raise ValueError("Conflicting ledger event")

        events[event.event_id] = event

    lock_moderation_transaction(db)

    try:
        for event in sorted(
            events.values(),
            key=lambda item: (item.created_at, item.event_id),
        ):
            params = {
                "event_id": event.event_id,
                "skill_id": event.skill_id,
                "admin_id": event.admin_id,
                "reason": event.reason,
                "created_at": event.created_at,
            }

            existing = db.execute(
                text("""
                    SELECT skill_id, admin_id, reason,
                           action, created_at
                    FROM moderation_audit_log
                    WHERE id = :event_id
                """),
                params,
            ).mappings().one_or_none()

            if existing is not None:
                expected = {
                    "skill_id": event.skill_id,
                    "admin_id": event.admin_id,
                    "reason": event.reason,
                    "action": "takedown",
                    "created_at": event.created_at,
                }

                if dict(existing) != expected:
                    raise ValueError("Conflicting audit event")

            fingerprints = set(event.spec_fingerprints)

            specs = db.execute(
                text("""
                    SELECT spec_data FROM skill_versions
                    WHERE skill_id = :skill_id
                """),
                params,
            ).scalars().all()

            fingerprints.update(
                fingerprint_spec(spec) for spec in specs
            )

            for fingerprint in fingerprints:
                db.execute(
                    text("""
                        INSERT INTO moderation_blocklist
                            (fingerprint, skill_id)
                        VALUES (:fingerprint, :skill_id)
                        ON CONFLICT (fingerprint) DO NOTHING
                    """),
                    {**params, "fingerprint": fingerprint},
                )

            for checksum in event.package_checksums:
                db.execute(
                    text("""
                        INSERT INTO moderation_package_blocklist
                            (checksum, skill_id)
                        VALUES (:checksum, :skill_id)
                        ON CONFLICT (checksum) DO NOTHING
                    """),
                    {**params, "checksum": checksum},
                )

            db.execute(
                text("""
                    INSERT INTO moderation_package_blocklist
                        (checksum, skill_id)
                    SELECT p.checksum, v.skill_id
                    FROM packages p
                    JOIN skill_versions v
                      ON v.id = p.skill_version_id
                    WHERE v.skill_id = :skill_id
                    ON CONFLICT (checksum) DO NOTHING
                """),
                params,
            )

            db.execute(
                text("""
                    UPDATE skills
                    SET is_public = FALSE,
                        taken_down_at = :created_at,
                        taken_down_by = :admin_id,
                        takedown_reason = :reason
                    WHERE id = :skill_id
                      AND taken_down_at IS NULL
                """),
                params,
            )

            db.execute(
                text("""
                    INSERT INTO moderation_audit_log
                        (id, skill_id, admin_id,
                         action, reason, created_at)
                    VALUES
                        (:event_id, :skill_id, :admin_id,
                         'takedown', :reason, :created_at)
                    ON CONFLICT (id) DO NOTHING
                """),
                params,
            )

        db.commit()

    except Exception:
        db.rollback()
        raise

    return len(events)
