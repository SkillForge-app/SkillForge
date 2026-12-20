"""Package retention (DevOps): deletes old and taken-down skill packages from skillforge-packages.

The packages bucket is DevOps's to prune (data/docs/object-storage.md, sections 4 and 5: "Backend never deletes").
Keys: <skill_id>/<version>/<platform>/package.zip (the final key approved on 8 December 2026).

Backend decides, this job carries out (Backend #146, 7a20852; #156, 57b8fb9). Backend marks a package row
pending_deletion (backend/app/services/retention_lifecycle.py, mark_pending_deletion, run by Backend's marking worker
`python -m backend.app.services.retention_worker`: the `mark` step below) and stops signing links to it. After a grace
period (below) the job deletes the object and reports each attempt through Backend's SECURITY DEFINER function
public.report_package_deletion(package_id, attempt_id, result): 'deleted' moves the row to deleted, 'failed' keeps it
pending_deletion for the next run. The job never writes a table: its role, skillforge_package_retention, has SELECT on
the columns it reads and EXECUTE on that one function (Backend's backend/scripts/retention_permissions.sql).

A key is deleted only when both agree:
  Backend    its package row is pending_deletion, and pending_deletion_at is at least the grace period old (the
             database's clock; the function checks its own 15 minutes again);
  the rule   this job's own reading of the same inputs says the key goes:
    hold       a skill with Backend's retention_hold set loses nothing: no delete, no report, not even of rows marked
               before the hold was set;
    retention  per skill, keep the 5 highest successful versions and every version in use; delete the other
               successful versions, all their platforms together. A version that is not successful is never deleted
               by retention. This is Backend's rule (backend/app/services/retention.py, #123), applied per skill: a
               version whose metadata is incomplete is held (kept), not guessed, and the skill's other versions go
               on, as Backend's worker does (#156). retention_successful and retention_in_use are Backend's: read
               from its skill_versions, never worked out here;
    takedown   overrides retention, after Backend's 30 days (TAKEDOWN_RETENTION): every version and every platform of a
               taken-down skill goes, in use or not, but a version whose metadata is incomplete (held, as Backend
               does). Until then, nothing of it goes.
A key the rule deletes but Backend has not marked (or not a grace period ago) waits. A key Backend marked that the rule
keeps is held for a human, and not reported. A marked row whose object is already gone (an earlier run deleted it but
could not report) is reported 'deleted'.

Each key is deleted under Backend's advisory lock (LOCK_KEY, the one lock_moderation_transaction takes for moderation,
holds, marking and download links), in its own transaction: take the lock, read that skill again and plan it again
(still pending_deletion, grace over, no hold, the rule still deletes it), delete, confirm, report, commit. A key that
fails the re-check is skipped (`skipped_on_recheck`) and not reported; so is the second of two runs racing on one key.

Where it reads from, all read-only:
  Backend's database   skills (taken_down_at, retention_hold); skill_versions (version_number, retention_successful,
                       retention_in_use); packages (id, target_platform, storage_key, deletion_status,
                       pending_deletion_at). Its own role has SELECT on those columns and nothing else
                       (init/db-init.sh), and EXECUTE on report_package_deletion.
  skillforge-ledger    the takedown events (ledger/<yyyy>/<mm>/<event_id>.json, Backend's BE-14 TakedownLedgerEvent).
                       Backend writes the event before its database commit, and a database restored from a backup can
                       lose a takedown the ledger kept (backend/app/services/moderation_ledger.py replays it), so a
                       takedown counts when its ledger event exists. The job lists and gets there; its S3 identity
                       has no put or delete on the ledger (init/s3-init.sh), and no code here writes to it.
  skillforge-packages  the objects themselves (list). The only bucket anything is deleted from.

The grace period: a link Backend signed just before it marked the row stays valid for the link's whole TTL, so the
grace is that TTL plus a margin: PACKAGE_RETENTION_PRESIGN_TTL_SECONDS (default 900, Backend's DOWNLOAD_TTL_SECONDS in
backend/app/services/package_storage.py) + PACKAGE_RETENTION_GRACE_MARGIN_SECONDS (default 300): 20 minutes. Each must
be a whole number of seconds above 0, and the sum at least 900 (report_package_deletion refuses a report before 15
minutes) and at most 7 days; anything else and the run deletes nothing and exits 1 (the schedule refuses to start).
Every run logs the grace it uses on its first line (`start`).

Dry run by default: it plans and logs what it would delete and report. Deletion and reports only with --apply.

    python package_retention.py run [--apply] [--max-deletes N]
    python package_retention.py schedule [--once]               once a day at PACKAGE_RETENTION_AT (UTC)
    python package_retention.py mark                            Backend's marking worker, once (in Backend's image)
    python package_retention.py schedule --step mark [--once]   that, once a day at PACKAGE_RETENTION_MARK_AT (UTC)
    python package_retention.py healthcheck

`mark` runs in Backend's image with Backend's own DATABASE_URL (compose.package-retention.yaml,
package-retention-mark-schedule), never with this job's credentials. Off by default, like deletion. Two switches,
both must be on: this deployment's PACKAGE_RETENTION_MARKING_APPLY and Backend's own RETENTION_MARKING_ENABLED (#156,
57b8fb9; read by Backend's settings, default false). Either one off: one `marking_disabled` line naming it, Backend's
worker not run, nothing read, exit 0 (Backend's worker has no mode that writes nothing; with its switch off it only
logs and returns). Real marking and deletion need PACKAGE_RETENTION_APPLY too. When both are on, it runs Backend's
worker only when the deletion pass can follow it: exit 0 and a `mark_skipped` line when the worker module is not in
this Backend (before #156), Backend's settings have no RETENTION_MARKING_ENABLED (before 57b8fb9: its worker would mark
unconditionally), or report_package_deletion is not installed (before #146); exit 1, nothing marked, when Backend's
settings cannot be read, or when the function is there but
skillforge_package_retention cannot execute it; otherwise the worker's own result (0, or 1 when it failed). The marking
schedule runs at least the grace period before the deletion pass, so what it marks is due by then.

Exit codes of `run`: 0 done, or skipped because report_package_deletion is not installed (a Backend without #146: the
`start` line and one `skipped` line, nothing read or deleted); 1 nothing or not everything was deleted and reported
because of an error (the grace settings are invalid, an input could not be read completely, a ledger event is not
understood, the function exists but the role cannot execute it, the plan is over --max-deletes, a delete, a re-check
or a report failed); 3 done, but some skills were held for a human (see the `held` lines). Every line on stdout is one
JSON object (event "package_retention"); the last is the summary, except for a skipped run.

Environment: DATABASE_URL, S3_ENDPOINT, S3_ACCESS_KEY, S3_SECRET_KEY, S3_REGION (default us-east-1),
PACKAGE_RETENTION_MAX_DELETES (default 1000), PACKAGE_RETENTION_PRESIGN_TTL_SECONDS (default 900),
PACKAGE_RETENTION_GRACE_MARGIN_SECONDS (default 300). The schedules: PACKAGE_RETENTION_AT (HH:MM UTC, default 05:00),
PACKAGE_RETENTION_MARK_AT (HH:MM UTC, default 04:30; at least the grace before PACKAGE_RETENTION_AT),
PACKAGE_RETENTION_APPLY (deletion), PACKAGE_RETENTION_MARKING_APPLY and RETENTION_MARKING_ENABLED (Backend's marking),
each exactly true or false (default false; anything else stops both schedules), PACKAGE_RETENTION_TIMEOUT (seconds,
default 3600).
How to run it, and the tests: devops/package-retention/README.md.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

PACKAGES_BUCKET = "skillforge-packages"
LEDGER_BUCKET = "skillforge-ledger"
KEEP = 5
MAX_VERSION = 2147483647
PLATFORMS = ("claude_code", "codex")  # DE's closed list (object-storage.md, "The final package key")
STATUSES = ("active", "pending_deletion", "deleted")  # Backend's packages.deletion_status
LEDGER_MAX_BYTES = 1 << 20
# The grace period: presigned-link TTL + margin, from the environment (grace_from_env).
PRESIGN_TTL_ENV = "PACKAGE_RETENTION_PRESIGN_TTL_SECONDS"
GRACE_MARGIN_ENV = "PACKAGE_RETENTION_GRACE_MARGIN_SECONDS"
DEFAULT_PRESIGN_TTL = 900  # Backend's DOWNLOAD_TTL_SECONDS (backend/app/services/package_storage.py, 7a20852)
DEFAULT_GRACE_MARGIN = 300
# report_package_deletion refuses a report before pending_deletion_at + 15 minutes (be_retention_results): a shorter
# grace would delete objects whose reports Backend then refuses.
BACKEND_MIN_GRACE = 15 * 60
MAX_GRACE = 7 * 24 * 3600
REPORT_FUNCTION = "public.report_package_deletion(uuid, uuid, text)"
REPORT_TRIES = 3
# Backend's 30 days before a taken-down skill's packages may go (TAKEDOWN_RETENTION_PERIOD in
# backend/app/services/retention_lifecycle.py, #156 57b8fb9).
TAKEDOWN_RETENTION = timedelta(days=30)
# Backend's shared transaction lock (lock_moderation_transaction in backend/app/services/moderation_blocklist.py):
# moderation, retention holds, marking and download links all take it. Each key is deleted and reported under it.
LOCK_KEY = 140014
# Waiting longer than this for the lock fails that key (retried, then exit 1); it never blocks a run for good.
LOCK_TIMEOUT_MS = 60_000
RETENTION_ROLE = "skillforge_package_retention"
# Backend's marking worker (#156), run by `mark` in Backend's image.
MARK_MODULE = "backend.app.services.retention_worker"

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_VERSION = r"[1-9][0-9]{0,9}"
FINAL_KEY = re.compile(rf"({_UUID})/({_VERSION})/(claude_code|codex)/package\.zip")
UNDER_SKILL = re.compile(rf"({_UUID})/.+")
UNDER_VERSION = re.compile(rf"({_UUID})/({_VERSION})/.+")
LEDGER_KEY = re.compile(rf"ledger/([0-9]{{4}})/([0-9]{{2}})/({_UUID})\.json")
UUID_ONLY = re.compile(_UUID)

EXIT_OK, EXIT_ERROR, EXIT_HELD = 0, 1, 3
ENTRYPOINT = "/app/entrypoint.sh"
STATE = Path("/tmp/package-retention-schedule.json")
HEARTBEAT_SECONDS = 30
STALE_SECONDS = 120
KILL_GRACE = 30


def log(what: str, **fields: Any) -> None:
    line = {"event": "package_retention", "what": what, "ts": datetime.now(UTC).isoformat(timespec="seconds"), **fields}
    print(json.dumps(line, sort_keys=True), flush=True)


class InputError(Exception):
    """An input could not be read completely or is not understood: nothing is deleted."""


class ConfigError(ValueError):
    """The grace settings are invalid: nothing is read or deleted."""


@dataclass(frozen=True)
class Grace:
    presign_ttl: int
    margin: int

    @property
    def seconds(self) -> int:
        return self.presign_ttl + self.margin

    def fields(self) -> dict[str, Any]:
        return {
            "grace_seconds": self.seconds,
            "grace": str(timedelta(seconds=self.seconds)),
            "presign_ttl_seconds": self.presign_ttl,
            "grace_margin_seconds": self.margin,
        }


def grace_from_env(env: dict[str, str] | None = None) -> Grace:
    """TTL + margin, each a whole number of seconds above 0 (unset or empty: the default), the sum between Backend's
    15 minutes and MAX_GRACE. Anything else raises ConfigError: the caller deletes nothing."""
    env = os.environ if env is None else env

    def seconds(name: str, default: int) -> int:
        raw = (env.get(name) or "").strip()
        if not raw:
            return default
        if not re.fullmatch(r"[0-9]{1,9}", raw):
            raise ConfigError(f"{name} must be a whole number of seconds, got {raw!r}")
        if int(raw) <= 0:
            raise ConfigError(f"{name} must be more than 0, got {raw!r}")
        return int(raw)

    grace = Grace(seconds(PRESIGN_TTL_ENV, DEFAULT_PRESIGN_TTL), seconds(GRACE_MARGIN_ENV, DEFAULT_GRACE_MARGIN))
    if grace.seconds < BACKEND_MIN_GRACE:
        raise ConfigError(
            f"{PRESIGN_TTL_ENV} + {GRACE_MARGIN_ENV} is {grace.seconds} s, under Backend's {BACKEND_MIN_GRACE} s"
            " (report_package_deletion refuses a report before 15 minutes)"
        )
    if grace.seconds > MAX_GRACE:
        raise ConfigError(f"{PRESIGN_TTL_ENV} + {GRACE_MARGIN_ENV} is {grace.seconds} s, over {MAX_GRACE} s (7 days)")
    return grace


# ------------------------------------------------------------------ what the plan is made from
@dataclass(frozen=True)
class Version:
    successful: bool | None
    in_use: bool | None


@dataclass(frozen=True)
class PackageRow:
    version: int
    platform: str
    storage_key: str
    status: str
    package_id: str = ""
    due: bool = False  # pending_deletion, and pending_deletion_at at least the grace ago (the database's clock)


@dataclass
class SkillRecord:
    taken_down: bool = False
    # taken_down_at at least TAKEDOWN_RETENTION ago, by the database's clock (as Backend's takedown_retention_eligible).
    takedown_due: bool = False
    # Backend's skills.retention_hold (NULL counts as a hold).
    retention_hold: bool = False
    versions: dict[int, Version] = field(default_factory=dict)
    packages: list[PackageRow] = field(default_factory=list)


@dataclass(frozen=True)
class Takedown:
    event_id: str
    skill_id: str
    key: str
    # The latest takedown event's created_at (UTC): the 30 days count from it too.
    created_at: datetime


@dataclass
class Plan:
    rule: dict[str, str] = field(default_factory=dict)  # key -> "retention" or "takedown": what the rule removes
    deletes: dict[str, str] = field(default_factory=dict)  # the part of `rule` Backend has marked, grace over
    waiting: dict[str, str] = field(default_factory=dict)  # the rest of `rule`: Backend has not marked it (yet)
    absent: list[str] = field(default_factory=list)  # marked, grace over, object already gone: reported 'deleted'
    ids: dict[str, str] = field(default_factory=dict)  # key -> packages.id, for every key in deletes and absent
    held: list[dict[str, Any]] = field(default_factory=list)  # needs a human: the run exits 3
    notes: list[dict[str, Any]] = field(default_factory=list)  # kept on purpose, for the record
    # skill -> "retention_hold" or "takedown_retention_period": nothing of it is deleted or reported, marked or not.
    protected: dict[str, str] = field(default_factory=dict)

    def hold(self, skill_id: str, reason: str, **fields: Any) -> None:
        self.held.append({"skill_id": skill_id, "reason": reason, **fields})

    def note(self, skill_id: str, reason: str, **fields: Any) -> None:
        self.notes.append({"skill_id": skill_id, "reason": reason, **fields})


def parse_takedown(key: str, body: bytes) -> Takedown:
    """One ledger file, checked strictly. Anything not understood is an InputError (the run deletes nothing)."""
    m = LEDGER_KEY.fullmatch(key)
    if not m:
        raise InputError(f"ledger: unexpected key {key!r} (expected ledger/<yyyy>/<mm>/<event_id>.json)")
    year, month, key_event = m.groups()
    try:
        event = json.loads(body)
    except ValueError as exc:
        raise InputError(f"ledger: {key} is not JSON") from exc
    if not isinstance(event, dict):
        raise InputError(f"ledger: {key} is not a JSON object")
    version = event.get("schema_version")
    if type(version) is not int or version != 1:
        raise InputError(f"ledger: {key} has schema_version {version!r}; this job reads 1 only")
    if event.get("action") != "takedown":
        raise InputError(f"ledger: {key} has action {event.get('action')!r}; this job knows takedown only")
    event_id, skill_id = event.get("event_id"), event.get("skill_id")
    if event_id != key_event:
        raise InputError(f"ledger: {key} holds event_id {event_id!r}, not the one in its name")
    if not isinstance(skill_id, str) or not UUID_ONLY.fullmatch(skill_id):
        raise InputError(f"ledger: {key} has no valid skill_id (a lower-case UUID)")
    created = event.get("created_at")
    try:
        when = datetime.fromisoformat(created) if isinstance(created, str) else None
    except ValueError:
        when = None
    if when is None or when.utcoffset() != timedelta(0):
        raise InputError(f"ledger: {key} has no UTC created_at")
    if (f"{when.year:04d}", f"{when.month:02d}") != (year, month):
        raise InputError(f"ledger: {key} is filed under {year}/{month} but created_at is {created}")
    return Takedown(event_id=event_id, skill_id=skill_id, key=key, created_at=when)


# ------------------------------------------------------------------ the plan (pure: no I/O)
def plan(
    objects: Iterable[str],
    takedowns: dict[str, Takedown],
    db: dict[str, SkillRecord],
    now: datetime | None = None,
) -> Plan:
    """Which keys of skillforge-packages to delete and report, and which skills to hold. Never raises on data.

    First the rule (`rule`: what retention and takedowns remove), then Backend's marks: a key is deleted only if the
    rule removes it AND its row is due (pending_deletion, grace over). A protected skill (Backend's retention hold, or a
    takedown in its 30 days) is in no part of the plan but `protected` and the notes. `now` (UTC) is only for the
    ledger's takedown times; the database's times are compared on the database's clock.
    """
    now = now or datetime.now(UTC)
    objects = list(objects)
    final: dict[str, dict[int, list[str]]] = defaultdict(lambda: defaultdict(list))
    other: dict[str, list[str]] = defaultdict(list)  # keys under a skill's prefix that are not final keys
    result = Plan()
    for key in objects:
        m = FINAL_KEY.fullmatch(key)
        if m and int(m[2]) <= MAX_VERSION:
            final[m[1]][int(m[2])].append(key)
        elif (u := UNDER_SKILL.fullmatch(key)) is not None:
            other[u[1]].append(key)
        # Anything else (no skill-id prefix) is not a package key: never touched.

    for skill in sorted(set(final) | set(other) | set(takedowns)):
        record = db.get(skill)
        event = takedowns.get(skill)
        if event is not None and (record is None or not record.taken_down):
            # Backend writes the event first; a failed commit or a restored database leaves the DB without it.
            result.hold(
                skill,
                "takedown_not_in_database",
                event=event.key,
                action="Backend replays the ledger (moderation_ledger.replay_takedown_ledger)",
            )
        if record is not None and record.retention_hold:
            # Backend's hold wins over everything, rows it marked before the hold included.
            result.protected[skill] = "retention_hold"
            continue
        if event is not None:
            if other[skill]:
                # e.g. chatgpt or generic: outside DE's platform list, so not a final key this job may delete.
                result.hold(skill, "takedown_left_other_keys", keys=sorted(other[skill]))
            # 30 days from the later of the two times: the ledger's (this job's clock) and the database's (its own).
            ledger_due = now - event.created_at >= TAKEDOWN_RETENTION
            database_due = record is None or not record.taken_down or record.takedown_due
            if not (ledger_due and database_due):
                result.protected[skill] = "takedown_retention_period"
                continue
            # As Backend's takedown marking: a version whose metadata is incomplete is held, the others go.
            incomplete = incomplete_versions(record) if record is not None else []
            if incomplete:
                result.hold(skill, "retention_metadata_incomplete", versions=incomplete)
            for version, keys in final[skill].items():
                if version not in incomplete:
                    for key in keys:
                        result.rule[key] = "takedown"
            continue

        if record is None:
            if final[skill]:
                result.note(skill, "no_database_record", versions=sorted(final[skill]), kept=True)
            continue
        if record.taken_down:
            # Never produced by Backend's code (the ledger is written first): not acted on as a takedown.
            result.hold(skill, "takedown_without_ledger_event", action="check the ledger and Backend's database")
            if not record.takedown_due:
                # Still a takedown to Backend: its 30 days protect the skill here too.
                result.protected[skill] = "takedown_retention_period"
                continue

        # A version whose metadata is incomplete is held (kept, never deleted); the skill's other versions go on, as in
        # Backend's verified_candidates (#156). A successful one still counts among the 5 highest: whatever its
        # missing value turns out to be, that keeps at least as much as the full metadata would.
        incomplete = incomplete_versions(record)
        if incomplete:
            result.hold(skill, "retention_metadata_incomplete", versions=incomplete)
        bad = sorted(
            {
                p.version
                for p in record.packages
                if p.storage_key != f"{skill}/{p.version}/{p.platform}/package.zip" or p.status not in STATUSES
            }
        )
        if bad:
            result.hold(skill, "package_row_not_understood", versions=bad)
            continue

        successful = sorted((v for v, meta in record.versions.items() if meta.successful), reverse=True)
        protected = set(successful[:KEEP])
        protected |= {v for v, meta in record.versions.items() if meta.in_use}
        protected |= set(incomplete)
        # As Backend's rule: a version with a package on another platform is kept whole. Unlike Backend's marking,
        # deletion_status does not protect a version here: this is the check of Backend's marks, so a version Backend
        # marked must still be one the rule removes.
        protected |= {p.version for p in record.packages if p.platform not in PLATFORMS}
        protected |= {int(m[2]) for key in other[skill] if (m := UNDER_VERSION.fullmatch(key)) is not None}
        for version in successful:
            if version not in protected:
                for key in final[skill].get(version, []):
                    result.rule[key] = "retention"
        unknown = sorted(set(final[skill]) - set(record.versions))
        if unknown:
            result.note(skill, "versions_without_database_row", versions=unknown, kept=True)
    # Skills with rows but no object left (and no ledger event) were not visited: their marked rows would be reported
    # absent. A hold or a takedown in its 30 days protects them too.
    for skill, record in db.items():
        if skill in result.protected:
            continue
        if record.retention_hold:
            result.protected[skill] = "retention_hold"
        elif record.taken_down and not record.takedown_due:
            result.protected[skill] = "takedown_retention_period"
    select_marked(result, set(objects), db)
    return result


def incomplete_versions(record: SkillRecord) -> list[int]:
    """Versions with retention_successful or retention_in_use NULL (Backend's to fill in)."""
    return sorted(v for v, meta in record.versions.items() if meta.successful is None or meta.in_use is None)


def select_marked(result: Plan, present: set[str], db: dict[str, SkillRecord]) -> None:
    """Backend's marks against the rule: fills deletes, waiting, absent and ids, and holds what they disagree on."""
    skipped_by_skill: dict[str, list[str]] = {}
    for skill in sorted(db):
        disagree, deleted_present = [], []
        skipped = skipped_by_skill.setdefault(skill, [])
        protected = result.protected.get(skill)
        for row in db[skill].packages:
            key = row.storage_key
            if key != f"{skill}/{row.version}/{row.platform}/package.zip":
                continue  # held as package_row_not_understood; never deleted, never reported
            if row.status == "deleted" and key in present:
                deleted_present.append(key)
            if not row.due:
                continue
            if protected:
                skipped.append(key)  # marked (perhaps before the hold or the takedown): not deleted, not reported
            elif key in result.rule:
                result.deletes[key] = result.rule[key]
                result.ids[key] = row.package_id
            elif key not in present:
                result.absent.append(key)
                result.ids[key] = row.package_id
            else:
                disagree.append(key)
        if disagree:
            # Backend marked it; the rule keeps it. Nothing deleted, nothing reported: the row stays pending_deletion.
            result.hold(skill, "marked_but_rule_keeps", keys=sorted(disagree))
        if deleted_present:
            result.note(skill, "object_of_deleted_row", keys=sorted(deleted_present), kept=True)
    for skill, why in sorted(result.protected.items()):
        result.note(skill, why, skipped_marked=sorted(skipped_by_skill.get(skill, [])), kept=True)
    result.waiting = {key: why for key, why in result.rule.items() if key not in result.deletes}
    result.absent.sort()


def why_not(record: SkillRecord | None, key: str, package_id: str, again: Plan) -> str:
    """Why a key planned for deletion (or an absent report) no longer qualifies, for the `skipped_on_recheck` line."""
    skill = key.split("/", 1)[0]
    row = next((p for p in record.packages if p.storage_key == key), None) if record else None
    if row is None:
        return "row_gone"
    if row.package_id != package_id:
        return "row_replaced"
    if row.status != "pending_deletion":
        return f"now_{row.status}"
    if not row.due:
        return "not_due"
    if skill in again.protected:
        return again.protected[skill]
    return "rule_keeps"


# ------------------------------------------------------------------ reading the inputs
def s3_client(read_timeout: int = 60, max_attempts: int = 5) -> Any:
    """The job's S3 client. The deletion pass uses a shorter timeout and fewer tries (locked_s3_client): it holds
    Backend's lock while it deletes, and Backend's moderation and download links wait for it."""
    import boto3
    from botocore.config import Config

    for name in ("S3_ENDPOINT", "S3_ACCESS_KEY", "S3_SECRET_KEY"):
        if not os.environ.get(name):
            raise InputError(f"{name} is not set")
    return boto3.client(
        "s3",
        endpoint_url=os.environ["S3_ENDPOINT"],
        aws_access_key_id=os.environ["S3_ACCESS_KEY"],
        aws_secret_access_key=os.environ["S3_SECRET_KEY"],
        region_name=os.environ.get("S3_REGION") or "us-east-1",
        config=Config(
            s3={"addressing_style": "path"},
            connect_timeout=min(10, read_timeout),
            read_timeout=read_timeout,
            retries={"max_attempts": max_attempts, "mode": "standard"},
        ),
    )


def locked_s3_client() -> Any:
    return s3_client(read_timeout=10, max_attempts=2)


def list_keys(s3: Any, bucket: str, prefix: str = "") -> list[str]:
    keys: list[str] = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        keys.extend(item["Key"] for item in page.get("Contents", []))
    return keys


def read_takedowns(s3: Any) -> dict[str, Takedown]:
    takedowns: dict[str, Takedown] = {}
    for key in sorted(list_keys(s3, LEDGER_BUCKET)):
        body = s3.get_object(Bucket=LEDGER_BUCKET, Key=key)["Body"].read(LEDGER_MAX_BYTES + 1)
        if len(body) > LEDGER_MAX_BYTES:
            raise InputError(f"ledger: {key} is larger than {LEDGER_MAX_BYTES} bytes")
        event = parse_takedown(key, body)
        first = takedowns.get(event.skill_id)
        if first is None:
            takedowns[event.skill_id] = event  # the first event (sorted keys: oldest month first) is reported
        elif event.created_at > first.created_at:
            takedowns[event.skill_id] = replace(first, created_at=event.created_at)  # the 30 days count from the last
    return takedowns


# Backend owns these values: retention_successful and retention_in_use are read as Backend wrote them, never worked out
# here. `takedown_due` and `due` use the database's clock, as Backend's marking and report_package_deletion do.
# A NULL retention_hold counts as a hold.
SQL_SKILLS = """
    SELECT id::text, taken_down_at IS NOT NULL,
           coalesce(taken_down_at <= clock_timestamp() - make_interval(days => %(takedown_days)s::integer), false),
           coalesce(retention_hold, true)
    FROM skills
"""
SQL_VERSIONS = "SELECT skill_id::text, version_number, retention_successful, retention_in_use FROM skill_versions"
SQL_PACKAGES = """
    SELECT v.skill_id::text, v.version_number, p.target_platform, p.storage_key, p.deletion_status, p.id::text,
           coalesce(p.deletion_status = 'pending_deletion'
                    AND p.pending_deletion_at <= clock_timestamp() - make_interval(secs => %(grace)s::integer), false)
    FROM packages p JOIN skill_versions v ON v.id = p.skill_version_id
"""
# The same three, for one skill (the re-check under the lock).
SQL_ONE_SKILL = (
    SQL_SKILLS + " WHERE id = %(skill)s::uuid",
    SQL_VERSIONS + " WHERE skill_id = %(skill)s::uuid",
    SQL_PACKAGES + " WHERE v.skill_id = %(skill)s::uuid",
)
SQL_LOCK = "SELECT pg_advisory_xact_lock(%s::bigint)"
# Backend's function exists, and this role may execute it. Checked by every run, the dry run too.
SQL_CAN_REPORT = """
    SELECT to_regprocedure(%(fn)s) IS NOT NULL,
           coalesce(has_function_privilege(to_regprocedure(%(fn)s), 'EXECUTE'), false)
"""
SQL_REPORT = "SELECT public.report_package_deletion(%s::uuid, %s::uuid, %s)"


def report_function_state() -> str:
    """'missing' (Backend without #146: the run skips), 'not_granted' (the run exits 1) or 'ok'. Read first, before any
    other input, so a Backend without the function costs nothing but this one query."""
    import psycopg

    url = os.environ.get("DATABASE_URL")
    if not url:
        raise InputError("DATABASE_URL is not set")
    with psycopg.connect(url, connect_timeout=10, options="-c statement_timeout=120000") as conn:
        conn.read_only = True
        exists, can = conn.execute(SQL_CAN_REPORT, {"fn": REPORT_FUNCTION}).fetchone()
    if not exists:
        return "missing"
    return "ok" if can else "not_granted"


def load(cur: Any, grace_seconds: int, skill: str | None = None) -> dict[str, SkillRecord]:
    """The three tables (or one skill's rows of them) through a cursor. A row is due when it has been pending_deletion
    for grace_seconds; a takedown is due when taken_down_at is TAKEDOWN_RETENTION old."""
    db: dict[str, SkillRecord] = defaultdict(SkillRecord)
    args = {"grace": grace_seconds, "takedown_days": TAKEDOWN_RETENTION.days, "skill": skill}
    sql_skills, sql_versions, sql_packages = SQL_ONE_SKILL if skill else (SQL_SKILLS, SQL_VERSIONS, SQL_PACKAGES)
    for skill_id, taken_down, takedown_due, retention_hold in cur.execute(sql_skills, args):
        db[skill_id].taken_down = bool(taken_down)
        db[skill_id].takedown_due = bool(takedown_due)
        db[skill_id].retention_hold = bool(retention_hold)
    for skill_id, version, successful, in_use in cur.execute(sql_versions, args):
        db[skill_id].versions[int(version)] = Version(successful, in_use)
    for skill_id, version, platform, key, status, package_id, due in cur.execute(sql_packages, args):
        db[skill_id].packages.append(PackageRow(int(version), platform, key, status, package_id, bool(due)))
    return dict(db)


def read_database(grace_seconds: int) -> dict[str, SkillRecord]:
    """One read-only, repeatable-read transaction: a consistent snapshot of the three tables. A row is due when it has
    been pending_deletion for grace_seconds."""
    import psycopg

    url = os.environ.get("DATABASE_URL")
    if not url:
        raise InputError("DATABASE_URL is not set")
    with psycopg.connect(url, connect_timeout=10, options="-c statement_timeout=120000") as conn:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        conn.read_only = True
        with conn.transaction(), conn.cursor() as cur:
            exists, can = cur.execute(SQL_CAN_REPORT, {"fn": REPORT_FUNCTION}).fetchone()
            if not exists:
                raise InputError(f"{REPORT_FUNCTION} is missing: Backend's migration be_retention_results (#146)")
            if not can:
                raise InputError(
                    f"this role cannot execute {REPORT_FUNCTION}: Backend's backend/scripts/retention_permissions.sql"
                    " has not run (package-retention-backend-grant runs it, after package-retention-db-init)"
                )
            return load(cur, grace_seconds)


class LockedDatabase:
    """The deletion pass's one connection. Each key gets its own transaction, READ COMMITTED and READ WRITE, that first
    takes Backend's advisory lock (LOCK_KEY), and in it the re-check, the delete and the report.

    READ COMMITTED, not REPEATABLE READ: each statement after the lock sees what was committed before the lock was
    granted (a hold, or the other run's report). A REPEATABLE READ snapshot would be taken when the lock is requested,
    before the wait. The role's transactions are read-only by default; these are READ WRITE, which lets the SECURITY
    DEFINER report_package_deletion write. The role itself still has no write right on any table.
    """

    def __init__(self, url: str, grace_seconds: int) -> None:
        import psycopg

        self.url, self.grace_seconds, self.conn = url, grace_seconds, None
        # A broken connection, a lock or statement timeout: the key is tried again (the same attempt_id once the
        # object is deleted).
        self.retryable: tuple[type[BaseException], ...] = (psycopg.OperationalError,)

    @contextlib.contextmanager
    def locked(self) -> Any:
        import psycopg

        if self.conn is None:
            self.conn = psycopg.connect(
                self.url,
                connect_timeout=10,
                options=f"-c statement_timeout=60000 -c lock_timeout={LOCK_TIMEOUT_MS}",
            )
            self.conn.isolation_level = psycopg.IsolationLevel.READ_COMMITTED
            self.conn.read_only = False
        with self.conn.transaction():
            self.conn.execute(SQL_LOCK, (LOCK_KEY,))
            yield self

    def load_skill(self, skill: str) -> dict[str, SkillRecord]:
        with self.conn.cursor() as cur:
            return load(cur, self.grace_seconds, skill)

    def report(self, package_id: str, attempt_id: str, result: str) -> str:
        return str(self.conn.execute(SQL_REPORT, (package_id, attempt_id, result)).fetchone()[0])

    def close(self) -> None:
        if self.conn is not None:
            try:
                self.conn.close()
            finally:
                self.conn = None


def still_listed(s3: Any, key: str) -> bool:
    """Whether the key is in skillforge-packages (a list: the job's identity has no get or head on packages)."""
    page = s3.list_objects_v2(Bucket=PACKAGES_BUCKET, Prefix=key, MaxKeys=10)
    return any(item["Key"] == key for item in page.get("Contents", []))


def delete_confirmed(s3: Any, key: str) -> bool:
    """Delete one key from skillforge-packages and list to confirm it is gone. Never raises."""
    try:
        s3.delete_object(Bucket=PACKAGES_BUCKET, Key=key)
        if still_listed(s3, key):
            log("delete_failed", key=key, detail="still listed after the delete")
            return False
    except Exception as exc:  # noqa: BLE001 - every failure is reported and the run exits 1
        log("delete_failed", key=key, error=type(exc).__name__, detail=str(exc)[:300])
        return False
    return True


def recheck_key(
    database: Any, first: Plan, key: str, reason: str | None, objects: list[str], takedowns: dict[str, Takedown]
) -> str | None:
    """Under the lock: the key's skill read again and planned again. None if the key still goes (the same reason and
    row; for an absent key, still absent and due), else why not."""
    skill = key.split("/", 1)[0]
    fresh = database.load_skill(skill)
    again = plan(
        [o for o in objects if o.startswith(skill + "/")],
        {s: t for s, t in takedowns.items() if s == skill},
        fresh,
    )
    package_id = first.ids[key]
    if reason is not None and again.deletes.get(key) == reason and again.ids.get(key) == package_id:
        return None
    if reason is None and key in again.absent and again.ids.get(key) == package_id:
        return None
    return why_not(fresh.get(skill), key, package_id, again)


def delete_and_report(
    s3: Any,
    database: Any,
    first: Plan,
    deletes: dict[str, str],
    absent: list[str],
    objects: list[str],
    takedowns: dict[str, Takedown],
) -> dict[str, Any]:
    """Each key in its own locked transaction: re-check, delete from skillforge-packages and list to confirm (absent
    keys: confirm they are still not listed), report the attempt (a fresh attempt_id), commit. Returns the counts and
    the problems."""
    out: dict[str, Any] = {"deleted": 0, "failed": 0, "reported": 0, "skipped_on_recheck": 0, "problems": []}
    for key in sorted(deletes):
        one_key(s3, database, first, key, deletes[key], objects, takedowns, out)
    for key in absent:
        one_key(s3, database, first, key, None, objects, takedowns, out)
    return out


def one_key(
    s3: Any,
    database: Any,
    first: Plan,
    key: str,
    reason: str | None,
    objects: list[str],
    takedowns: dict[str, Takedown],
    out: dict[str, Any],
) -> None:
    """One key (reason None: a marked row whose object is already gone). A retryable database error before the delete
    starts the key over, re-check included; after it, only the report is sent again, with the SAME attempt_id (the
    function records an attempt once and answers a repeat with the row's status)."""
    package_id = first.ids[key]
    attempt_id: str | None = None
    result, fields = "", {}
    for attempt in range(1, REPORT_TRIES + 1):
        stage = "recheck" if attempt_id is None else "report"
        try:
            with database.locked():
                if attempt_id is None:
                    why = recheck_key(database, first, key, reason, objects, takedowns)
                    if why is not None:
                        out["skipped_on_recheck"] += 1
                        log("skipped_on_recheck", key=key, package_id=package_id, why=why)
                        return
                    if reason is None:
                        stage = "absent_check"
                        if still_listed(s3, key):  # it came back since the listing: the next run plans it again
                            log("absent_reappeared", key=key)
                            out["problems"].append(key)
                            return
                        result, fields = "deleted", {"reason": "already_absent"}
                    else:
                        gone = delete_confirmed(s3, key)
                        if gone:
                            out["deleted"] += 1
                            log("deleted", key=key, reason=reason)
                        else:
                            out["failed"] += 1
                            out["problems"].append(key)
                        result, fields = ("deleted" if gone else "failed"), {"reason": reason}
                    attempt_id = str(uuid.uuid4())
                stage = "report"
                status = database.report(package_id, attempt_id, result)
        except database.retryable as exc:
            database.close()
            if attempt < REPORT_TRIES:
                log("retry", key=key, stage=stage, attempt=attempt, error=type(exc).__name__)
                time.sleep(2 * attempt)
                continue
            failed_line(stage, key, package_id, attempt_id, result, exc)
            out["problems"].append(key)
            return
        except Exception as exc:  # noqa: BLE001 - rolled back; the row stays pending_deletion for the next run
            database.close()
            failed_line(stage, key, package_id, attempt_id, result, exc)
            out["problems"].append(key)
            return
        out["reported"] += 1
        log("reported", key=key, package_id=package_id, attempt_id=attempt_id, result=result, status=status, **fields)
        return


def failed_line(stage: str, key: str, package_id: str, attempt_id: str | None, result: str, exc: BaseException) -> None:
    detail = str(exc).splitlines()[0][:300] if str(exc) else ""
    if stage == "report":
        log(
            "report_failed",
            key=key,
            package_id=package_id,
            attempt_id=attempt_id,
            result=result,
            error=type(exc).__name__,
            detail=detail,
        )
    else:
        log(f"{stage}_failed", key=key, package_id=package_id, error=type(exc).__name__, detail=detail)


# ------------------------------------------------------------------ run
def run(apply: bool, max_deletes: int) -> int:
    mode = "apply" if apply else "dry-run"
    summary: dict[str, Any] = {"mode": mode, "deleted": 0, "reported": 0}
    try:
        grace = grace_from_env()
    except ConfigError as exc:
        # Fail closed: no grace we can trust, so nothing is read or deleted.
        log("config_error", mode=mode, detail=str(exc))
        log("summary", **summary, exit_code=EXIT_ERROR, nothing_deleted=True)
        return EXIT_ERROR
    log("start", mode=mode, max_deletes=max_deletes, **grace.fields())
    try:
        state = report_function_state()
    except Exception as exc:  # noqa: BLE001 - the database can't be read: no deletion at all
        log("input_error", error=type(exc).__name__, detail=str(exc)[:500])
        log("summary", **summary, exit_code=EXIT_ERROR, nothing_deleted=True)
        return EXIT_ERROR
    if state == "missing":
        # Backend's #146 is not deployed yet: nothing can be reported, so nothing is deleted. A clean skip, not a red
        # run. A function that exists but is not granted goes on, and read_database refuses it (exit 1).
        log("skipped", mode=mode, detail="report_package_deletion not installed, skipping", nothing_deleted=True)
        return EXIT_OK
    try:
        s3 = s3_client()
        objects = list_keys(s3, PACKAGES_BUCKET)
        takedowns = read_takedowns(s3)
        first = plan(objects, takedowns, read_database(grace.seconds))
    except Exception as exc:  # noqa: BLE001 - any failure to read means no deletion at all
        log("input_error", error=type(exc).__name__, detail=str(exc)[:500])
        log("summary", **summary, exit_code=EXIT_ERROR, nothing_deleted=True)
        return EXIT_ERROR

    summary |= {
        "objects": len(objects),
        "takedown_events": len(takedowns),
        "held": len(first.held),
        "notes": len(first.notes),
        "waiting": len(first.waiting),
    }
    for item in first.held:
        log("held", **item)
    for item in first.notes:
        log("note", **item)
    for key in sorted(first.waiting):
        log(
            "waiting",
            key=key,
            reason=first.waiting[key],
            detail="not marked pending_deletion by Backend, or the grace period is not over",
        )
    deletes, absent = dict(first.deletes), list(first.absent)
    by_reason = {why: sum(1 for r in deletes.values() if r == why) for why in ("retention", "takedown")}
    summary["planned"] = by_reason
    summary["absent"] = len(absent)
    if len(deletes) > max_deletes:
        log(
            "refused",
            planned=len(deletes),
            max_deletes=max_deletes,
            detail="more deletions than --max-deletes: check the plan (dry run), then raise the limit for one run",
        )
        log("summary", **summary, exit_code=EXIT_ERROR, nothing_deleted=True)
        return EXIT_ERROR
    for key in sorted(deletes):
        log("delete" if apply else "would_delete", key=key, reason=deletes[key], package_id=first.ids[key])
    for key in absent:
        log("report_absent" if apply else "would_report_absent", key=key, package_id=first.ids[key])
    code = EXIT_HELD if first.held else EXIT_OK
    if apply and (deletes or absent):
        # Each key under Backend's lock, re-checked first: a hold set, a row reported by another run or a version put
        # in use since the plan was read is skipped, and not reported.
        database = LockedDatabase(os.environ.get("DATABASE_URL", ""), grace.seconds)
        try:
            done = delete_and_report(locked_s3_client(), database, first, deletes, absent, objects, takedowns)
        finally:
            database.close()
        summary |= {
            "deleted": done["deleted"],
            "failed": done["failed"],
            "reported": done["reported"],
            "skipped_on_recheck": done["skipped_on_recheck"],
        }
        if done["problems"]:
            summary["not_done"] = sorted(set(done["problems"]))
            code = EXIT_ERROR
    log("summary", **summary, exit_code=code)
    return code


# ------------------------------------------------------------------ mark (Backend's marking worker, in its image)
# The deletion pass can follow only if the function is there and the job's role may execute it. The pending keys
# before and after give what the worker marked (its own log line has the count only, at INFO, which it does not print).
SQL_MARK_STATE = """
    SELECT to_regprocedure(%(fn)s) IS NOT NULL,
           CASE WHEN to_regprocedure(%(fn)s) IS NULL OR to_regrole(%(role)s) IS NULL THEN false
                ELSE has_function_privilege(%(role)s, to_regprocedure(%(fn)s), 'EXECUTE') END
"""
SQL_PENDING = "SELECT storage_key FROM packages WHERE deletion_status = 'pending_deletion'"


def mark_module_present() -> bool:
    import importlib.util

    try:
        return importlib.util.find_spec(MARK_MODULE) is not None
    except ModuleNotFoundError:  # backend.app.services itself is missing
        return False


def mark_database(url: str) -> tuple[bool, bool, set[str]]:
    """(function installed, the job's role may execute it, the pending keys), read-only."""
    import psycopg

    with psycopg.connect(url, connect_timeout=10, options="-c statement_timeout=120000") as conn:
        conn.read_only = True
        exists, granted = conn.execute(SQL_MARK_STATE, {"fn": REPORT_FUNCTION, "role": RETENTION_ROLE}).fetchone()
        pending = {row[0] for row in conn.execute(SQL_PENDING)}
    return bool(exists), bool(granted), pending


def pending_keys(url: str) -> set[str]:
    import psycopg

    with psycopg.connect(url, connect_timeout=10, options="-c statement_timeout=120000") as conn:
        conn.read_only = True
        return {row[0] for row in conn.execute(SQL_PENDING)}


MARKING_APPLY_ENV = "PACKAGE_RETENTION_MARKING_APPLY"
# Backend's own switch (#156, 57b8fb9, backend/app/core/config.py): Settings.RETENTION_MARKING_ENABLED, true only for
# "true" (after strip and lower), default false. Its worker marks nothing while it is off.
BACKEND_MARKING_ENV = "RETENTION_MARKING_ENABLED"
# Asks Backend's own settings, in a child process as Backend's own test does (importing them validates Backend's config).
BACKEND_SWITCH_PROBE = (
    "from backend.app.core.config import settings; print(repr(getattr(settings, 'RETENTION_MARKING_ENABLED', None)))"
)


def exact_flag(name: str, env: dict[str, str] | None = None) -> bool:
    """A switch that is exactly true or false (unset or empty: false). Anything else is a ConfigError: Backend would
    read `True` as on and `yes` as off, so this deployment refuses both rather than guess what was meant."""
    env = os.environ if env is None else env
    flag = env.get(name, "false")
    if flag not in ("true", "false", ""):
        raise ConfigError(f"{name} must be exactly true or false, got {flag!r}")
    return flag == "true"


def marking_apply(env: dict[str, str] | None = None) -> bool:
    """PACKAGE_RETENTION_MARKING_APPLY, this deployment's switch."""
    return exact_flag(MARKING_APPLY_ENV, env)


def marking_switches(env: dict[str, str] | None = None) -> tuple[bool, bool]:
    """(PACKAGE_RETENTION_MARKING_APPLY, RETENTION_MARKING_ENABLED), both checked. Marking needs both."""
    return marking_apply(env), exact_flag(BACKEND_MARKING_ENV, env)


def marking_on(env: dict[str, str] | None = None) -> bool:
    return all(marking_switches(env))


def backend_marking_switch() -> bool | None:
    """RETENTION_MARKING_ENABLED as Backend's own settings read it; None when this Backend has no such setting."""
    answer = subprocess.run(
        [sys.executable, "-c", BACKEND_SWITCH_PROBE], capture_output=True, text=True, timeout=120, check=False
    )
    if answer.returncode != 0:
        raise InputError(f"Backend's settings could not be read (exit {answer.returncode}): {answer.stderr[-400:]}")
    lines = answer.stdout.strip().splitlines()
    value = {"True": True, "False": False, "None": None}.get(lines[-1] if lines else "", "?")
    if value == "?":
        raise InputError(f"Backend's settings gave an unexpected RETENTION_MARKING_ENABLED: {answer.stdout[-200:]!r}")
    return value


def mark() -> int:
    """Backend's marking worker, once: `python -m backend.app.services.retention_worker`, as Backend wrote it. Runs in
    Backend's image with Backend's DATABASE_URL. Off unless both switches are on: PACKAGE_RETENTION_MARKING_APPLY (this
    deployment) and RETENTION_MARKING_ENABLED (Backend's, #156 57b8fb9). Either off: Backend's worker is not run at all,
    and nothing is read. Fails closed as the deletion pass does."""
    try:
        ours, backends = marking_switches()
    except ConfigError as exc:
        log("mark_error", detail=str(exc))
        log("mark_summary", exit_code=EXIT_ERROR, nothing_marked=True)
        return EXIT_ERROR
    if not ours:
        log(
            "marking_disabled",
            switch=MARKING_APPLY_ENV,
            detail=f"{MARKING_APPLY_ENV} is not true: Backend's worker not run, nothing marked",
        )
        return EXIT_OK
    if not backends:
        log(
            "marking_disabled",
            switch=BACKEND_MARKING_ENV,
            detail=f"{BACKEND_MARKING_ENV} (Backend's switch) is not true: Backend's worker not run, nothing marked",
        )
        return EXIT_OK
    log("mark_start", module=MARK_MODULE)
    if not mark_module_present():
        log("mark_skipped", detail=f"{MARK_MODULE} is not in this Backend (before #156), skipping", nothing_marked=True)
        return EXIT_OK
    try:
        switch = backend_marking_switch()
    except Exception as exc:  # noqa: BLE001 - Backend's switch can't be read: nothing is marked
        log("mark_error", error=type(exc).__name__, detail=str(exc)[:500])
        log("mark_summary", exit_code=EXIT_ERROR, nothing_marked=True)
        return EXIT_ERROR
    if switch is not True:
        detail = (
            f"this Backend's settings have no {BACKEND_MARKING_ENV} (before #156 57b8fb9): its worker marks"
            " unconditionally, skipping"
            if switch is None
            else f"Backend's settings read {BACKEND_MARKING_ENV} as off, skipping"
        )
        log("mark_skipped", detail=detail, nothing_marked=True)
        return EXIT_OK
    # SQLAlchemy's URL (postgresql+psycopg://) for psycopg itself.
    url = os.environ.get("DATABASE_URL", "").replace("postgresql+psycopg://", "postgresql://", 1)
    try:
        if not url:
            raise InputError("DATABASE_URL is not set")
        exists, granted, before = mark_database(url)
    except Exception as exc:  # noqa: BLE001 - the database can't be read: nothing is marked
        log("mark_error", error=type(exc).__name__, detail=str(exc)[:500])
        log("mark_summary", exit_code=EXIT_ERROR, nothing_marked=True)
        return EXIT_ERROR
    if not exists:
        log("mark_skipped", detail="report_package_deletion not installed, skipping", nothing_marked=True)
        return EXIT_OK
    if not granted:
        log(
            "mark_refused",
            detail=f"{RETENTION_ROLE} cannot execute {REPORT_FUNCTION}: Backend's retention_permissions.sql has not run"
            " (package-retention-backend-grant runs it); nothing is marked that the deletion pass could not report",
        )
        log("mark_summary", exit_code=EXIT_ERROR, nothing_marked=True)
        return EXIT_ERROR
    worker = subprocess.run([sys.executable, "-m", MARK_MODULE], check=False)
    try:
        newly = sorted(pending_keys(url) - before)
    except Exception as exc:  # noqa: BLE001 - only the count is lost
        log("mark_error", error=type(exc).__name__, detail=f"counting the marks: {str(exc)[:400]}")
        newly = []
    for key in newly:
        log("marked", key=key)
    code = EXIT_OK if worker.returncode == 0 else EXIT_ERROR
    log("mark_summary", exit_code=code, worker_exit_code=worker.returncode, marked=len(newly))
    return code


# ------------------------------------------------------------------ schedule
def clock(name: str, default: str) -> tuple[int, int]:
    at = os.environ.get(name, default).strip()
    hh, sep, mm = at.partition(":")
    if not (sep and hh.isdigit() and mm.isdigit() and 0 <= int(hh) < 24 and 0 <= int(mm) < 60):
        raise SystemExit(f"schedule: {name} must be HH:MM (UTC), got {at!r}")
    return int(hh), int(mm)


def schedule_settings(step: str = "delete") -> tuple[tuple[int, int], bool, int]:
    """(when, apply, timeout) for the deletion schedule or the marking one. Both check every setting of both, so a
    marking time that leaves the deletion pass no grace stops both."""
    at = clock("PACKAGE_RETENTION_AT", "05:00")
    mark_at = clock("PACKAGE_RETENTION_MARK_AT", "04:30")
    flag = os.environ.get("PACKAGE_RETENTION_APPLY", "false")
    if flag not in ("true", "false", ""):
        raise SystemExit(
            f"schedule: PACKAGE_RETENTION_APPLY must be exactly true or false, got {flag!r}; nothing was run"
        )
    timeout = os.environ.get("PACKAGE_RETENTION_TIMEOUT", "3600")
    if not timeout.isdigit() or int(timeout) <= 0:
        raise SystemExit(f"schedule: PACKAGE_RETENTION_TIMEOUT must be a positive number of seconds, got {timeout!r}")
    try:
        grace = grace_from_env()
        marking_switches()
    except ConfigError as exc:
        raise SystemExit(f"schedule: {exc}; nothing was run") from None
    # Minutes from the marking run to the deletion pass, around the clock.
    gap = ((at[0] * 60 + at[1]) - (mark_at[0] * 60 + mark_at[1])) % (24 * 60)
    if gap * 60 < grace.seconds:
        raise SystemExit(
            f"schedule: PACKAGE_RETENTION_MARK_AT ({mark_at[0]:02d}:{mark_at[1]:02d}) must be at least the grace"
            f" ({grace.seconds} s) before PACKAGE_RETENTION_AT ({at[0]:02d}:{at[1]:02d}), so that what Backend marks is"
            " due by the deletion pass; nothing was run"
        )
    return (mark_at if step == "mark" else at), flag == "true", int(timeout)


def read_state() -> dict[str, Any]:
    try:
        return json.loads(STATE.read_text()) if STATE.exists() else {}
    except (OSError, ValueError):
        return {}


def write_state(**fields: Any) -> None:
    state = read_state()
    state.update(fields, heartbeat=time.time())
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(STATE)


class Stop(Exception):
    pass


def on_signal(signum: int, _frame: Any) -> None:
    raise Stop(signal.Signals(signum).name)


def scheduled_run(apply: bool, timeout: int, step: str = "delete") -> int:
    if step == "mark":
        # In Backend's image, with Backend's own DATABASE_URL from the environment (as its API and migrate have it).
        argv = [sys.executable, str(Path(__file__).resolve()), "mark"]
        mode = "mark" if marking_on() else "mark-disabled"
    else:
        # Through the entrypoint every time: it reads the secret files again, so a rotated key is used by the next run.
        argv = [ENTRYPOINT, sys.executable, str(Path(__file__).resolve()), "run"] + (["--apply"] if apply else [])
        mode = "apply" if apply else "dry-run"
    log("schedule_run", mode=mode)
    started = time.monotonic()
    child = subprocess.Popen(argv)
    try:
        code = child.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        log("schedule_timeout", mode=mode, seconds=timeout)
        child.terminate()
        try:
            child.wait(timeout=KILL_GRACE)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        code = 124
    except Stop:
        child.terminate()
        try:
            child.wait(timeout=KILL_GRACE)
        except subprocess.TimeoutExpired:
            child.kill()
        raise
    log("schedule_done", mode=mode, exit_code=code, seconds=round(time.monotonic() - started, 3))
    write_state(last={"exit_code": code, "mode": mode, "run": datetime.now(UTC).isoformat(timespec="seconds")})
    return code


def next_run(now: datetime, at: tuple[int, int]) -> datetime:
    due = now.replace(hour=at[0], minute=at[1], second=0, microsecond=0)
    return due if due > now else due + timedelta(days=1)


def schedule(once: bool, step: str = "delete") -> int:
    at, apply, timeout = schedule_settings(step)
    if step == "mark":
        mode = "mark" if marking_on() else "mark-disabled"
    else:
        mode = "apply" if apply else "dry-run"
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    try:
        if once:
            return scheduled_run(apply, timeout, step)
        write_state()
        log("schedule_started", mode=mode, at=f"{at[0]:02d}:{at[1]:02d}", **grace_from_env().fields())
        due = next_run(datetime.now(UTC), at)
        while True:
            log("schedule_waiting", next_run=due.isoformat(timespec="seconds"), mode=mode)
            while (left := (due - datetime.now(UTC)).total_seconds()) > 0:
                time.sleep(min(HEARTBEAT_SECONDS, left))
                write_state()
            scheduled_run(apply, timeout, step)
            due = next_run(max(datetime.now(UTC), due), at)
    except Stop as stop:
        log("schedule_stopped", signal=str(stop))
        return 0


def healthcheck() -> int:
    """Unhealthy when the heartbeat is older than 120 s, or the last run did not exit 0 (until the next one does)."""
    try:
        state = json.loads(STATE.read_text())
    except (OSError, ValueError):
        return 1
    if time.time() - float(state.get("heartbeat", 0)) > STALE_SECONDS:
        return 1
    return 0 if state.get("last", {}).get("exit_code", 0) == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run_p = sub.add_parser("run", help="plan, and with --apply delete")
    run_p.add_argument("--apply", action="store_true", help="really delete (default: dry run)")
    run_p.add_argument(
        "--max-deletes",
        type=int,
        default=None,
        help="refuse to delete anything if the plan has more (default PACKAGE_RETENTION_MAX_DELETES or 1000)",
    )
    sched = sub.add_parser("schedule", help="run once a day at PACKAGE_RETENTION_AT (or _MARK_AT) (UTC)")
    sched.add_argument("--once", action="store_true", help="run now, once, with PACKAGE_RETENTION_APPLY, and exit")
    sched.add_argument(
        "--step",
        choices=("delete", "mark"),
        default="delete",
        help="delete: this job (default); mark: Backend's marking worker, in Backend's image",
    )
    sub.add_parser("mark", help="Backend's marking worker, once (in Backend's image)")
    sub.add_parser("healthcheck")
    args = parser.parse_args(argv)
    if args.command == "healthcheck":
        return healthcheck()
    if args.command == "schedule":
        return schedule(args.once, args.step)
    if args.command == "mark":
        return mark()
    limit = args.max_deletes
    if limit is None:
        raw = os.environ.get("PACKAGE_RETENTION_MAX_DELETES", "1000")
        if not raw.isdigit():
            parser.error(f"PACKAGE_RETENTION_MAX_DELETES must be a whole number, got {raw!r}")
        limit = int(raw)
    if limit < 0:
        parser.error("--max-deletes must be 0 or more")
    return run(args.apply, limit)


if __name__ == "__main__":
    sys.exit(main())
