"""The restore drill's takedown (devops/backup/drill.sh seeded): Backend's own takedown_skill, the code path the admin
API uses, so the event goes to the ledger bucket (LedgerStorage.append) and then to the database, as in real use.

Runs in the API image, in the drill's SOURCE project only (compose service `api`, for Backend's S3 settings):

    python /opt/drill_takedown.py <skill_id> <admin_id> <reason>

Prints the skill's id, taken_down_at and taken_down_by. Exit 1 if Backend refuses (an HTTPException: 403, 404, 503).
"""
from __future__ import annotations

import sys
from uuid import UUID


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print("usage: drill_takedown.py <skill_id> <admin_id> <reason>", file=sys.stderr)
        return 2
    from fastapi import HTTPException

    from backend.app.db.models import User
    from backend.app.db.session import SessionLocal
    from backend.app.services.moderation import takedown_skill

    with SessionLocal() as db:
        admin = db.get(User, UUID(argv[2]))
        if admin is None:
            print(f"drill-takedown: no user {argv[2]}", file=sys.stderr)
            return 1
        try:
            skill = takedown_skill(db, UUID(argv[1]), admin, argv[3])
        except HTTPException as exc:
            print(f"drill-takedown: Backend refused: {exc.status_code} {exc.detail}", file=sys.stderr)
            return 1
        print(f"{skill.id}\t{skill.taken_down_at.isoformat()}\t{skill.taken_down_by}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
