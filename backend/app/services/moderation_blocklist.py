"""BE-14: Block republication of taken-down skill content."""

import hashlib
import json
from copy import deepcopy
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session


def fingerprint_spec(spec: dict[str, Any]) -> str:
    normalized = deepcopy(spec)

    skill = normalized.get("skill", {})
    skill.pop("name", None)
    skill.pop("version", None)

    payload = json.dumps(
        normalized,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )

    return hashlib.sha256(
        payload.encode("utf-8")
    ).hexdigest()


def block_spec(
    db: Session,
    skill_id: UUID,
    spec: dict[str, Any],
) -> None:
    db.execute(
        text("""
            INSERT INTO moderation_blocklist (
                fingerprint, skill_id
            )
            VALUES (:fingerprint, :skill_id)
            ON CONFLICT (fingerprint) DO NOTHING
        """),
        {
            "fingerprint": fingerprint_spec(spec),
            "skill_id": skill_id,
        },
    )


def ensure_spec_not_blocked(
    db: Session,
    spec: dict[str, Any],
) -> None:
    blocked = db.execute(
        text("""
            SELECT EXISTS (
                SELECT 1
                FROM moderation_blocklist
                WHERE fingerprint = :fingerprint
            )
        """),
        {"fingerprint": fingerprint_spec(spec)},
    ).scalar_one()

    if blocked:
        raise HTTPException(
            status_code=409,
            detail="Skill content is under administrative moderation",
        )
