"""Backend's takedown-ledger replay, then a check that it took (OPS-12, devops/runbooks/backup-restore.md).

restore.sh runs this in the API image (compose service `migrate`: Backend's code and DATABASE_URL, nothing else),
mounted read-only, with the ledger on stdin as JSONL (`s3tool.py ledger-dump`):

    python /opt/ledger_replay.py < ledger.jsonl

The replay is Backend's own, replay_takedown_ledger (backend/app/services/moderation_ledger.py), the function
Backend's `backend/scripts/moderation_ledger.py replay` wraps; the image has app/ but not scripts/
(devops/docker/python.Dockerfile). It is idempotent and runs in one transaction: it applies every event or none.

Then, in a new session, every event must be in the database: its audit row (same skill, admin, action), its spec
fingerprints and package checksums blocked, and its skill, if the database has it, private and taken down. A skill
the database lacks (made after the backup) is fine: its fingerprints are blocked all the same.

Exit 0: replayed and checked. 1: the replay or the check failed. 3: this backend has no ledger replay (before
Backend's BE-14). The last line on stdout is a summary, tab-separated, for restore.sh's report.
"""
from __future__ import annotations

import io
import json
import sys


def say(message: str) -> None:
    print(f"ledger-replay: {message}", file=sys.stderr, flush=True)


def main() -> int:
    data = sys.stdin.read()
    try:
        from sqlalchemy import text

        from backend.app.db.session import SessionLocal
        from backend.app.services.moderation_ledger import replay_takedown_ledger
    except ImportError as exc:
        say(f"this backend has no ledger replay ({exc}): it needs Backend's BE-14 (backend/app/services/"
            "moderation_ledger.py). Build the API image from a backend that has it")
        return 3

    events = [json.loads(line) for line in data.splitlines() if line.strip()]
    try:
        with SessionLocal() as db:
            replayed = replay_takedown_ledger(db, io.StringIO(data))
    except Exception as exc:  # noqa: BLE001 - any failure is a failed replay; say which
        say(f"the replay FAILED, nothing was applied (one transaction): {type(exc).__name__}: {exc}")
        return 1
    say(f"Backend's replay: {replayed} events")

    problems: list[str] = []
    present = absent = 0
    with SessionLocal() as db:
        for event in events:
            ids = {"id": event["event_id"], "skill_id": event["skill_id"]}
            audit = db.execute(text(
                "SELECT skill_id::text AS skill_id, admin_id::text AS admin_id, action "
                "FROM moderation_audit_log WHERE id = :id"), ids).mappings().one_or_none()
            if audit is None:
                problems.append(f"{event['event_id']}: no audit row")
            elif dict(audit) != {"skill_id": event["skill_id"], "admin_id": event["admin_id"], "action": "takedown"}:
                problems.append(f"{event['event_id']}: the audit row differs from the ledger: {dict(audit)}")
            skill = db.execute(text(
                "SELECT is_public, taken_down_at IS NOT NULL AS taken_down FROM skills WHERE id = :skill_id"),
                ids).mappings().one_or_none()
            if skill is None:
                absent += 1
            else:
                present += 1
                if skill["is_public"] or not skill["taken_down"]:
                    problems.append(f"{event['event_id']}: skill {event['skill_id']} is not taken down")
            for column, table, values in (("fingerprint", "moderation_blocklist", event["spec_fingerprints"]),
                                          ("checksum", "moderation_package_blocklist", event["package_checksums"])):
                if values:
                    found = db.execute(text(f"SELECT count(*) FROM {table} WHERE {column} = ANY(:v)"),  # noqa: S608
                                       {"v": list(values)}).scalar_one()
                    if found != len(set(values)):
                        problems.append(f"{event['event_id']}: {len(set(values)) - found} of its {table} entries missing")
    for problem in problems[:20]:
        say(f"NOT APPLIED: {problem}")
    print(f"events\t{len(events)}\treplayed\t{replayed}\tskills_taken_down\t{present}\tskills_not_in_db\t{absent}"
          f"\tproblems\t{len(problems)}")
    if problems or replayed != len({e["event_id"] for e in events}):
        say(f"the check FAILED: {len(problems)} problem(s), {replayed} replayed of {len(events)} events")
        return 1
    say(f"checked: all {len(events)} events applied ({present} skills taken down, {absent} not in this database)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
