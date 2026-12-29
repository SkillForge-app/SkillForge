"""Package retention (DevOps): deletes old and taken-down skill packages from skillforge-packages.

The packages bucket is DevOps's to prune (data/docs/object-storage.md, sections 4 and 5: "Backend never deletes").
Keys: <skill_id>/<version>/<platform>/package.zip (the final key approved on 8 December 2026).

Backend decides, this job carries out (Backend #146, 7a20852). Backend marks a package row pending_deletion
(backend/app/services/retention_lifecycle.py, mark_pending_deletion) and stops signing links to it. After a grace period
(below) the job deletes the object and reports each attempt through Backend's SECURITY DEFINER function
public.report_package_deletion(package_id, attempt_id, result): 'deleted' moves the row to deleted, 'failed' keeps it
pending_deletion for the next run. The job never writes a table: its role, skillforge_package_retention, has SELECT on
the columns it reads and EXECUTE on that one function (Backend's backend/scripts/retention_permissions.sql).

A key is deleted only when both agree:
  Backend    its package row is pending_deletion, and pending_deletion_at is at least the grace period old (the
             database's clock; the function checks its own 15 minutes again);
  the rule   this job's own reading of the same inputs says the key goes:
    retention  per skill, keep the 5 highest successful versions and every version in use; delete the other
               successful versions, all their platforms together. A version that is not successful is never deleted
               by retention. This is Backend's rule (backend/app/services/retention.py, #123), applied per skill: a
               skill whose metadata is incomplete is held, not guessed.
    takedown   overrides retention: every version and every platform of a taken-down skill goes, in use or not.
A key the rule deletes but Backend has not marked (or not a grace period ago) waits. A key Backend marked that the rule
keeps is held for a human, and not reported. A marked row whose object is already gone (an earlier run deleted it but
could not report) is reported 'deleted'.

Where it reads from, all read-only:
  Backend's database   skills.taken_down_at; skill_versions (version_number, retention_successful,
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

Backend's own TTL, checked: `package-retention-backend-settings` (Backend's image, when the stack comes up) asks
Backend's code for DOWNLOAD_TTL_SECONDS in a child process, as the marking switch is read, and writes it to
PACKAGE_RETENTION_BACKEND_SETTINGS. Every run reads that file at start. --apply deletes nothing and exits 1 unless the
grace is at least Backend's TTL + 300 s, and also when the TTL could not be read (fail closed); a dry run warns.

Dry run by default: it plans and logs what it would delete and report. Deletion and reports only with --apply, and
--apply also needs PACKAGE_RETENTION_DELETE_APPROVED: the id of the shared integration test run that passed (a GitHub
Actions run id), set only after those tests pass and the team agrees. Unset (the default), --apply deletes nothing and
exits 1, saying why. PACKAGE_RETENTION_APPLY=true alone never deletes.

The approval is checked, not trusted: before anything is read, every run with an approval looks the run up through
GitHub's public API (SkillForge-app/SkillForge, no token). It must exist, be completed with conclusion success, be the
shared retention integration test workflow (.github/workflows/package-retention.yml, matched by path), have been created
within the last 7 days, and its head commit must be on DevOps or main. When that can't be shown (no network, a rate
limit, another run, a failed run, an older run, a commit on neither branch), --apply deletes nothing and exits 1
(delete_approval_unverified, saying why); a dry run warns.

    python package_retention.py run [--apply] [--max-deletes N]
    python package_retention.py schedule [--once]       once a day at PACKAGE_RETENTION_AT (UTC)
    python package_retention.py healthcheck
    python package_retention.py backend-settings --write FILE   in Backend's image: Backend's TTL into FILE

Exit codes of `run`: 0 done, or skipped because report_package_deletion is not installed (a Backend without #146: the
`start` line and one `skipped` line, nothing read or deleted); 1 nothing or not everything was deleted and reported
because of an error (the grace settings are invalid, an input could not be read completely, a ledger event is not
understood, the function exists but the role cannot execute it, the plan is over --max-deletes, a delete or a report
failed; with --apply also: PACKAGE_RETENTION_DELETE_APPROVED is unset or its run could not be verified, Backend's TTL
could not be read, or the grace is under Backend's TTL + 300 s); 3 done, but some skills were held for a human (see the `held` lines). Every line on stdout is one JSON object
(event "package_retention"); the last is the summary, except for a skipped run.

Environment: DATABASE_URL, S3_ENDPOINT, S3_ACCESS_KEY, S3_SECRET_KEY, S3_REGION (default us-east-1),
PACKAGE_RETENTION_MAX_DELETES (default 1000), PACKAGE_RETENTION_PRESIGN_TTL_SECONDS (default 900),
PACKAGE_RETENTION_GRACE_MARGIN_SECONDS (default 300), PACKAGE_RETENTION_DELETE_APPROVED (unset),
PACKAGE_RETENTION_BACKEND_SETTINGS (default /backend-settings/backend-settings.json). The schedule: PACKAGE_RETENTION_AT (HH:MM UTC, default 05:00),
PACKAGE_RETENTION_APPLY (exactly true or false), PACKAGE_RETENTION_TIMEOUT (seconds, default 3600).
How to run it, and the tests: devops/package-retention/README.md.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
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
# Deletion's second key (Yousef's review of #162): the id of the shared integration test run that passed. A GitHub Actions
# run id, digits only, so `true` or `yes` is never mistaken for an approval. Unset: --apply deletes nothing (exit 1).
APPROVAL_ENV = "PACKAGE_RETENTION_DELETE_APPROVED"
APPROVAL_FORMAT = re.compile(r"[1-9][0-9]{0,19}")
# Yousef's follow-up on #162: the run id is looked up, not just checked for shape. The run must be in this repository,
# completed with conclusion success, the shared retention integration test (this workflow, by path), and its head
# commit on one of these branches. GitHub's public API, no token: the repository is public, and one lookup a day (two
# or three requests) is far under the 60 an hour GitHub allows an address without one.
APPROVAL_REPO = "SkillForge-app/SkillForge"
APPROVAL_WORKFLOW = ".github/workflows/package-retention.yml"
APPROVAL_BRANCHES = ("DevOps", "main")
# #162 access review: the run must also be recent, so an old green run can't keep deletion on for good. Measured from
# the run's created_at (GitHub's clock) to now; a created_at more than the skew in the future is refused too.
APPROVAL_MAX_AGE = timedelta(days=7)
APPROVAL_CLOCK_SKEW = timedelta(minutes=5)
GITHUB_API = "https://api.github.com"
# Only for test-stack.sh's stub. Not in compose.package-retention.yaml's environment, so a deployment's .env can't set
# it; a run logs the API it asked on its `start` line (approval_api).
GITHUB_API_ENV = "PACKAGE_RETENTION_GITHUB_API"
GITHUB_TIMEOUT = 20
GITHUB_MAX_BYTES = 4 << 20
COMMIT_SHA = re.compile(r"[0-9a-f]{40}")
# Backend's effective presigned-link TTL, as Backend's code has it, written by package-retention-backend-settings.
BACKEND_SETTINGS_ENV = "PACKAGE_RETENTION_BACKEND_SETTINGS"
DEFAULT_BACKEND_SETTINGS = "/backend-settings/backend-settings.json"
BACKEND_TTL_SOURCE = "backend.app.services.package_storage.DOWNLOAD_TTL_SECONDS"
# What routes/runs.py signs links with. Asked in a child process, as the marking switch is (Backend's import may fail).
BACKEND_TTL_PROBE = (
    "from backend.app.services import package_storage; "
    "print(repr(getattr(package_storage, 'DOWNLOAD_TTL_SECONDS', None)))"
)
# --apply needs grace >= Backend's TTL + this.
BACKEND_TTL_MARGIN = 300
REPORT_FUNCTION = "public.report_package_deletion(uuid, uuid, text)"
REPORT_TRIES = 3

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


def delete_approval(env: dict[str, str] | None = None) -> str | None:
    """PACKAGE_RETENTION_DELETE_APPROVED: None when unset or empty, else the run id. Anything that is not a run id is a
    ConfigError (the job deletes nothing)."""
    env = os.environ if env is None else env
    raw = env.get(APPROVAL_ENV) or ""
    if not raw:
        return None
    if not APPROVAL_FORMAT.fullmatch(raw):
        raise ConfigError(
            f"{APPROVAL_ENV} must be the id of the passed shared integration test run (a GitHub Actions run id, digits"
            f" only), got {raw[:40]!r}"
        )
    return raw


class ApprovalError(Exception):
    """The approval's run could not be verified: --apply deletes nothing (exit 1), a dry run warns."""


class ApprovalNotFound(ApprovalError):
    pass


def github_api(env: dict[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    return (env.get(GITHUB_API_ENV) or GITHUB_API).rstrip("/")


def github_get(path: str) -> Any:
    """GET GITHUB_API + path, as JSON. ApprovalError for anything but a 200 with JSON: ApprovalNotFound for a 404."""
    request = urllib.request.Request(
        github_api() + path,
        headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "skillforge-package-retention",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=GITHUB_TIMEOUT) as answer:
            body = answer.read(GITHUB_MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        headers = exc.headers or {}
        exc.close()
        if exc.code in (403, 429) and (headers.get("x-ratelimit-remaining") == "0" or headers.get("retry-after")):
            reset = headers.get("x-ratelimit-reset", "")
            when = (
                f", it resets at {datetime.fromtimestamp(int(reset), UTC).isoformat(timespec='seconds')}"
                if reset.isdigit()
                else ""
            )
            raise ApprovalError(f"GitHub's API rate limit was hit (HTTP {exc.code}{when}): try again later") from None
        if exc.code == 404:
            raise ApprovalNotFound(f"GitHub's API answered 404 for {path}") from None
        raise ApprovalError(f"GitHub's API answered HTTP {exc.code} for {path}") from None
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise ApprovalError(f"GitHub's API could not be reached: {type(exc).__name__}: {reason}") from None
    if len(body) > GITHUB_MAX_BYTES:
        raise ApprovalError(f"GitHub's answer for {path} is over {GITHUB_MAX_BYTES} bytes")
    try:
        return json.loads(body)
    except ValueError:
        raise ApprovalError(f"GitHub's answer for {path} is not JSON") from None


def approval_created(found: dict[str, Any], run_id: str, now: datetime) -> datetime:
    """The run's created_at, if it is within APPROVAL_MAX_AGE of now; ApprovalError otherwise (fail closed)."""
    raw = found.get("created_at")
    try:
        created = datetime.fromisoformat(raw.replace("Z", "+00:00")) if isinstance(raw, str) else None
    except ValueError:
        created = None
    if created is None or created.tzinfo is None:
        raise ApprovalError(f"run {run_id} has no created_at GitHub's API could date ({str(raw)[:40]!r})")
    if created > now + APPROVAL_CLOCK_SKEW:
        raise ApprovalError(f"run {run_id} was created at {created.isoformat()}, in the future: refused")
    if now - created > APPROVAL_MAX_AGE:
        raise ApprovalError(
            f"run {run_id} was created at {created.isoformat()}, {(now - created).days} days ago: the approval must be"
            f" a run from the last {APPROVAL_MAX_AGE.days} days (run the shared integration tests again)"
        )
    return created


def verify_approval(run_id: str, get=None, now: datetime | None = None) -> dict[str, Any]:
    """The approval's run, as GitHub has it: what was verified, or ApprovalError saying why it isn't the approval."""
    get = get or github_get
    now = now or datetime.now(UTC)
    repo = APPROVAL_REPO
    try:
        found = get(f"/repos/{repo}/actions/runs/{run_id}")
    except ApprovalNotFound:
        raise ApprovalError(f"there is no run {run_id} in {repo}") from None
    if not isinstance(found, dict):
        raise ApprovalError(f"GitHub's answer for run {run_id} is not a run")
    if str(found.get("id")) != run_id or (found.get("repository") or {}).get("full_name") != repo:
        raise ApprovalError(f"GitHub's answer for run {run_id} is another run or another repository's")
    if found.get("path") != APPROVAL_WORKFLOW:
        raise ApprovalError(
            f"run {run_id} is the workflow {str(found.get('path'))[:100]!r}, not the shared retention integration test"
            f" ({APPROVAL_WORKFLOW})"
        )
    if found.get("status") != "completed" or found.get("conclusion") != "success":
        raise ApprovalError(
            f"run {run_id} did not pass: status {found.get('status')!r}, conclusion {found.get('conclusion')!r}"
            " (it must be completed, conclusion success)"
        )
    created = approval_created(found, run_id, now)
    sha = found.get("head_sha")
    if not isinstance(sha, str) or not COMMIT_SHA.fullmatch(sha):
        raise ApprovalError(f"run {run_id} has no head commit GitHub's API could name")
    for branch in APPROVAL_BRANCHES:
        try:
            compare = get(f"/repos/{repo}/compare/{urllib.parse.quote(branch)}...{sha}?per_page=1")
        except ApprovalNotFound:
            continue
        # base...head is "behind" (or "identical") when head is an ancestor of base: the commit is on that branch.
        if isinstance(compare, dict) and compare.get("status") in ("behind", "identical"):
            return {
                "run_id": run_id,
                "workflow": APPROVAL_WORKFLOW,
                "conclusion": "success",
                "head_sha": sha,
                "on_branch": branch,
                "created_at": created.isoformat(),
                "run_url": found.get("html_url"),
            }
    raise ApprovalError(
        f"run {run_id}'s head commit {sha[:12]} is on neither {' nor '.join(APPROVAL_BRANCHES)} (a branch that was not"
        " merged, or one merged since by squash or rebase)"
    )


def probe_backend_ttl() -> int:
    """Backend's DOWNLOAD_TTL_SECONDS, from Backend's own code (run in Backend's image). InputError if it can't be read."""
    try:
        answer = subprocess.run(
            [sys.executable, "-c", BACKEND_TTL_PROBE], capture_output=True, text=True, timeout=120, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InputError(f"Backend's code could not be asked: {type(exc).__name__}: {exc}") from exc
    if answer.returncode != 0:
        raise InputError(f"Backend's code could not be read (exit {answer.returncode}): {answer.stderr[-400:]}")
    lines = answer.stdout.strip().splitlines()
    last = lines[-1].strip() if lines else ""
    if last == "None":
        raise InputError(f"Backend's code has no {BACKEND_TTL_SOURCE}")
    if not re.fullmatch(r"[1-9][0-9]{0,8}", last):
        raise InputError(f"Backend's {BACKEND_TTL_SOURCE} is not a whole number of seconds: {answer.stdout[-200:]!r}")
    return int(last)


def write_backend_settings(path: str) -> int:
    """`backend-settings --write PATH`, in Backend's image: the TTL, or why it could not be read, as JSON in PATH. Exit 0
    either way (a run decides what an unreadable TTL means); 1 only when PATH can't be written."""
    out: dict[str, Any] = {"read_at": datetime.now(UTC).isoformat(timespec="seconds"), "source": BACKEND_TTL_SOURCE}
    try:
        out["download_ttl_seconds"] = probe_backend_ttl()
    except InputError as exc:
        out["error"] = str(exc)[:600]
    target = Path(path)
    tmp = target.with_name(target.name + ".tmp")
    try:
        tmp.write_text(json.dumps(out, sort_keys=True))
        tmp.chmod(0o644)
        tmp.replace(target)
    except OSError as exc:
        log("backend_settings_error", path=path, detail=f"{type(exc).__name__}: {exc}")
        return EXIT_ERROR
    log("backend_settings", path=path, **out)
    return EXIT_OK


def backend_ttl(env: dict[str, str] | None = None) -> int:
    """Backend's TTL from the file package-retention-backend-settings wrote. InputError when there is none."""
    env = os.environ if env is None else env
    path = Path(env.get(BACKEND_SETTINGS_ENV) or DEFAULT_BACKEND_SETTINGS)
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        raise InputError(
            f"{path} is missing: package-retention-backend-settings has not run (package-retention.sh up)"
        ) from None
    except (OSError, ValueError) as exc:
        raise InputError(f"{path} could not be read: {type(exc).__name__}") from exc
    if not isinstance(data, dict):
        raise InputError(f"{path} is not a JSON object")
    if data.get("error"):
        raise InputError(f"Backend's TTL could not be read when the stack came up: {str(data['error'])[:400]}")
    ttl = data.get("download_ttl_seconds")
    if type(ttl) is not int or not 0 < ttl <= MAX_GRACE:
        raise InputError(f"{path} has no valid download_ttl_seconds: {ttl!r}")
    return ttl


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
    versions: dict[int, Version] = field(default_factory=dict)
    packages: list[PackageRow] = field(default_factory=list)


@dataclass(frozen=True)
class Takedown:
    event_id: str
    skill_id: str
    key: str


@dataclass
class Plan:
    rule: dict[str, str] = field(default_factory=dict)  # key -> "retention" or "takedown": what the rule removes
    deletes: dict[str, str] = field(default_factory=dict)  # the part of `rule` Backend has marked, grace over
    waiting: dict[str, str] = field(default_factory=dict)  # the rest of `rule`: Backend has not marked it (yet)
    absent: list[str] = field(default_factory=list)  # marked, grace over, object already gone: reported 'deleted'
    ids: dict[str, str] = field(default_factory=dict)  # key -> packages.id, for every key in deletes and absent
    held: list[dict[str, Any]] = field(default_factory=list)  # needs a human: the run exits 3
    notes: list[dict[str, Any]] = field(default_factory=list)  # kept on purpose, for the record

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
    return Takedown(event_id=event_id, skill_id=skill_id, key=key)


# ------------------------------------------------------------------ the plan (pure: no I/O)
def plan(objects: Iterable[str], takedowns: dict[str, Takedown], db: dict[str, SkillRecord]) -> Plan:
    """Which keys of skillforge-packages to delete and report, and which skills to hold. Never raises on data.

    First the rule (`rule`: what retention and takedowns remove), then Backend's marks: a key is deleted only if the
    rule removes it AND its row is due (pending_deletion, grace over).
    """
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
        if skill in takedowns:
            for keys in final[skill].values():
                for key in keys:
                    result.rule[key] = "takedown"
            if record is None or not record.taken_down:
                # Backend writes the event first; a failed commit or a restored database leaves the DB without it.
                result.hold(
                    skill,
                    "takedown_not_in_database",
                    event=takedowns[skill].key,
                    action="Backend replays the ledger (moderation_ledger.replay_takedown_ledger)",
                )
            if other[skill]:
                # e.g. chatgpt or generic: outside DE's platform list, so not a final key this job may delete.
                result.hold(skill, "takedown_left_other_keys", keys=sorted(other[skill]))
            continue

        if record is None:
            if final[skill]:
                result.note(skill, "no_database_record", versions=sorted(final[skill]), kept=True)
            continue
        if record.taken_down:
            # Never produced by Backend's code (the ledger is written first): not acted on as a takedown.
            result.hold(skill, "takedown_without_ledger_event", action="check the ledger and Backend's database")

        incomplete = sorted(v for v, meta in record.versions.items() if meta.successful is None or meta.in_use is None)
        if incomplete:
            result.hold(skill, "retention_metadata_incomplete", versions=incomplete)
            continue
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
    select_marked(result, set(objects), db)
    return result


def select_marked(result: Plan, present: set[str], db: dict[str, SkillRecord]) -> None:
    """Backend's marks against the rule: fills deletes, waiting, absent and ids, and holds what they disagree on."""
    for skill in sorted(db):
        disagree, deleted_present = [], []
        for row in db[skill].packages:
            key = row.storage_key
            if key != f"{skill}/{row.version}/{row.platform}/package.zip":
                continue  # held as package_row_not_understood; never deleted, never reported
            if row.status == "deleted" and key in present:
                deleted_present.append(key)
            if not row.due:
                continue
            if key in result.rule:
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
    result.waiting = {key: why for key, why in result.rule.items() if key not in result.deletes}
    result.absent.sort()


def recheck(first: Plan, second: Plan) -> tuple[dict[str, str], list[str], list[str]]:
    """Delete and report only what both plans agree on (the database read again just before deleting): the same key,
    reason and package row. Returns (deletes, absent, dropped)."""
    keep = {
        key: why
        for key, why in first.deletes.items()
        if second.deletes.get(key) == why and second.ids.get(key) == first.ids[key]
    }
    absent = [key for key in first.absent if key in second.absent and second.ids.get(key) == first.ids[key]]
    dropped = sorted((set(first.deletes) - set(keep)) | (set(first.absent) - set(absent)))
    return keep, absent, dropped


# ------------------------------------------------------------------ reading the inputs
def s3_client() -> Any:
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
            connect_timeout=10,
            read_timeout=60,
            retries={"max_attempts": 5, "mode": "standard"},
        ),
    )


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
        takedowns.setdefault(event.skill_id, event)  # the first event (sorted keys: oldest month first) is reported
    return takedowns


SQL_SKILLS = "SELECT id::text, taken_down_at IS NOT NULL FROM skills"
SQL_VERSIONS = "SELECT skill_id::text, version_number, retention_successful, retention_in_use FROM skill_versions"
# `due` uses the database's clock, as report_package_deletion does (clock_timestamp()).
SQL_PACKAGES = """
    SELECT v.skill_id::text, v.version_number, p.target_platform, p.storage_key, p.deletion_status, p.id::text,
           coalesce(p.deletion_status = 'pending_deletion'
                    AND p.pending_deletion_at <= clock_timestamp() - make_interval(secs => %(grace)s::integer), false)
    FROM packages p JOIN skill_versions v ON v.id = p.skill_version_id
"""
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


def read_database(grace_seconds: int) -> dict[str, SkillRecord]:
    """One read-only, repeatable-read transaction: a consistent snapshot of the three tables. A row is due when it has
    been pending_deletion for grace_seconds."""
    import psycopg

    url = os.environ.get("DATABASE_URL")
    if not url:
        raise InputError("DATABASE_URL is not set")
    db: dict[str, SkillRecord] = defaultdict(SkillRecord)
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
            for skill, taken_down in cur.execute(SQL_SKILLS):
                db[skill].taken_down = bool(taken_down)
            for skill, version, successful, in_use in cur.execute(SQL_VERSIONS):
                db[skill].versions[int(version)] = Version(successful, in_use)
            for skill, version, platform, key, status, package_id, due in cur.execute(
                SQL_PACKAGES, {"grace": grace_seconds}
            ):
                db[skill].packages.append(PackageRow(int(version), platform, key, status, package_id, bool(due)))
    return dict(db)


class Reporter:
    """Reports each deletion attempt through Backend's report_package_deletion, one transaction per report.

    The role's transactions are read-only by default; these are opened READ WRITE, which lets the SECURITY DEFINER
    function write. The role itself still has no write right on any table. A report whose connection breaks is sent
    again with the SAME attempt_id: the function records an attempt once and answers a repeat with the row's status.
    """

    def __init__(self, url: str) -> None:
        self.url = url
        self.conn: Any = None

    def _connect(self) -> Any:
        import psycopg

        conn = psycopg.connect(self.url, connect_timeout=10, options="-c statement_timeout=60000")
        conn.read_only = False
        return conn

    def report(self, package_id: str, attempt_id: str, result: str) -> str:
        import psycopg

        for attempt in range(1, REPORT_TRIES + 1):
            try:
                if self.conn is None:
                    self.conn = self._connect()
                with self.conn.transaction():
                    return str(self.conn.execute(SQL_REPORT, (package_id, attempt_id, result)).fetchone()[0])
            except psycopg.OperationalError:
                self.close()
                if attempt == REPORT_TRIES:
                    raise
                time.sleep(2 * attempt)
        raise AssertionError("unreachable")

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


def delete_and_report(
    s3: Any, reporter: Any, deletes: dict[str, str], absent: list[str], ids: dict[str, str]
) -> dict[str, Any]:
    """Each key: delete it from skillforge-packages, list to confirm, and report the attempt (a fresh attempt_id).
    Absent keys: confirm they are not listed, and report 'deleted'. Returns the counts and the problems."""
    out: dict[str, Any] = {"deleted": 0, "failed": 0, "reported": 0, "problems": []}

    def send(key: str, result: str, **fields: Any) -> None:
        attempt_id = str(uuid.uuid4())
        try:
            status = reporter.report(ids[key], attempt_id, result)
        except Exception as exc:  # noqa: BLE001 - the row stays pending_deletion; the next run reports it again
            log(
                "report_failed",
                key=key,
                package_id=ids[key],
                attempt_id=attempt_id,
                result=result,
                error=type(exc).__name__,
                detail=str(exc).splitlines()[0][:300] if str(exc) else "",
            )
            out["problems"].append(key)
            return
        out["reported"] += 1
        log("reported", key=key, package_id=ids[key], attempt_id=attempt_id, result=result, status=status, **fields)

    for key in sorted(deletes):
        try:
            s3.delete_object(Bucket=PACKAGES_BUCKET, Key=key)
            gone = not still_listed(s3, key)
            if not gone:
                log("delete_failed", key=key, detail="still listed after the delete")
        except Exception as exc:  # noqa: BLE001 - every failure is reported and the run exits 1
            log("delete_failed", key=key, error=type(exc).__name__, detail=str(exc)[:300])
            gone = False
        if gone:
            out["deleted"] += 1
            log("deleted", key=key, reason=deletes[key])
        else:
            out["failed"] += 1
            out["problems"].append(key)
        send(key, "deleted" if gone else "failed", reason=deletes[key])

    for key in absent:
        try:
            listed = still_listed(s3, key)
        except Exception as exc:  # noqa: BLE001
            log("absent_check_failed", key=key, error=type(exc).__name__, detail=str(exc)[:300])
            out["problems"].append(key)
            continue
        if listed:  # it came back since the first listing: not reported, the next run plans it again
            log("absent_reappeared", key=key)
            out["problems"].append(key)
            continue
        send(key, "deleted", reason="already_absent")
    return out


# ------------------------------------------------------------------ run
def deletion_guards(
    grace: Grace, approval: str | None, approval_problem: str, ttl: int | None, ttl_problem: str
) -> list[dict[str, Any]]:
    """What stops --apply from deleting, in order; a dry run logs all but delete_not_approved as warnings. Empty: --apply
    may delete."""
    problems: list[dict[str, Any]] = []
    if approval is None:
        problems.append(
            {
                "what": "delete_not_approved",
                "detail": f"{APPROVAL_ENV} is not set: PACKAGE_RETENTION_APPLY alone never deletes. It is set to the id"
                " of the shared integration test run only after those tests pass and the team agrees (README)",
            }
        )
    elif approval_problem:
        problems.append(
            {
                "what": "delete_approval_unverified",
                "run_id": approval,
                "detail": f"{APPROVAL_ENV}={approval} could not be verified through GitHub's API: {approval_problem}",
            }
        )
    if ttl is None:
        problems.append({"what": "backend_ttl_unreadable", "detail": ttl_problem})
    elif grace.seconds < ttl + BACKEND_TTL_MARGIN:
        problems.append(
            {
                "what": "grace_under_backend_ttl",
                "grace_seconds": grace.seconds,
                "backend_ttl_seconds": ttl,
                "needed_seconds": ttl + BACKEND_TTL_MARGIN,
                "detail": f"the grace ({grace.seconds} s) is under Backend's DOWNLOAD_TTL_SECONDS ({ttl} s) +"
                f" {BACKEND_TTL_MARGIN} s: raise {PRESIGN_TTL_ENV} to at least Backend's TTL",
            }
        )
    return problems


def run(apply: bool, max_deletes: int) -> int:
    mode = "apply" if apply else "dry-run"
    summary: dict[str, Any] = {"mode": mode, "deleted": 0, "reported": 0}
    try:
        grace = grace_from_env()
        approval = delete_approval()
    except ConfigError as exc:
        # Fail closed: no grace (or approval) we can trust, so nothing is read or deleted.
        log("config_error", mode=mode, detail=str(exc))
        log("summary", **summary, exit_code=EXIT_ERROR, nothing_deleted=True)
        return EXIT_ERROR
    ttl, ttl_problem = None, ""
    try:
        ttl = backend_ttl()
    except InputError as exc:
        ttl_problem = str(exc)
    verified, approval_problem = None, ""
    if approval is not None:
        try:
            verified = verify_approval(approval)
        except ApprovalError as exc:
            approval_problem = str(exc)
    log(
        "start",
        mode=mode,
        max_deletes=max_deletes,
        **grace.fields(),
        backend_ttl_seconds=ttl,
        delete_approved=approval,
        delete_approval_verified=verified,
        approval_api=github_api() if approval is not None else None,
    )
    problems = deletion_guards(grace, approval, approval_problem, ttl, ttl_problem)
    if apply and problems:
        # Fail closed, before anything is read: nothing deleted, nothing reported.
        for problem in problems:
            log(**problem)
        log("summary", **summary, exit_code=EXIT_ERROR, nothing_deleted=True)
        return EXIT_ERROR
    for problem in problems:
        if problem["what"] != "delete_not_approved":  # a dry run deletes nothing anyway
            log(**problem, warning=True)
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
    if apply and (deletes or absent):
        try:
            deletes, absent, dropped = recheck(first, plan(objects, takedowns, read_database(grace.seconds)))
        except Exception as exc:  # noqa: BLE001
            log("input_error", error=type(exc).__name__, detail=f"re-reading the database: {str(exc)[:400]}")
            log("summary", **summary, exit_code=EXIT_ERROR, nothing_deleted=True)
            return EXIT_ERROR
        for key in dropped:
            log("dropped_on_recheck", key=key)
        summary["dropped_on_recheck"] = len(dropped)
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
        reporter = Reporter(os.environ.get("DATABASE_URL", ""))
        try:
            done = delete_and_report(s3, reporter, deletes, absent, first.ids)
        finally:
            reporter.close()
        summary |= {"deleted": done["deleted"], "failed": done["failed"], "reported": done["reported"]}
        if done["problems"]:
            summary["not_done"] = sorted(set(done["problems"]))
            code = EXIT_ERROR
    log("summary", **summary, exit_code=code)
    return code


# ------------------------------------------------------------------ schedule
def schedule_settings() -> tuple[tuple[int, int], bool, int]:
    """(at, apply, timeout). Invalid settings: SystemExit, the schedule does not start. PACKAGE_RETENTION_APPLY=true
    without PACKAGE_RETENTION_DELETE_APPROVED starts (each run then refuses, exit 1, and says why); so does one whose run
    can't be verified (each run looks it up again, so a rate limit or an outage costs one day, not the schedule)."""
    at = os.environ.get("PACKAGE_RETENTION_AT", "05:00").strip()
    hh, sep, mm = at.partition(":")
    if not (sep and hh.isdigit() and mm.isdigit() and 0 <= int(hh) < 24 and 0 <= int(mm) < 60):
        raise SystemExit(f"schedule: PACKAGE_RETENTION_AT must be HH:MM (UTC), got {at!r}")
    flag = os.environ.get("PACKAGE_RETENTION_APPLY", "false")
    if flag not in ("true", "false", ""):
        raise SystemExit(
            f"schedule: PACKAGE_RETENTION_APPLY must be exactly true or false, got {flag!r}; nothing was run"
        )
    timeout = os.environ.get("PACKAGE_RETENTION_TIMEOUT", "3600")
    if not timeout.isdigit() or int(timeout) <= 0:
        raise SystemExit(f"schedule: PACKAGE_RETENTION_TIMEOUT must be a positive number of seconds, got {timeout!r}")
    try:
        grace_from_env()
        delete_approval()
    except ConfigError as exc:
        raise SystemExit(f"schedule: {exc}; nothing was run") from None
    return (int(hh), int(mm)), flag == "true", int(timeout)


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


def scheduled_run(apply: bool, timeout: int) -> int:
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


def schedule(once: bool) -> int:
    at, apply, timeout = schedule_settings()
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    try:
        if once:
            return scheduled_run(apply, timeout)
        write_state()
        approval = delete_approval()
        log(
            "schedule_started",
            mode="apply" if apply else "dry-run",
            **grace_from_env().fields(),
            delete_approved=approval,
        )
        if apply and approval is None:
            log(
                "delete_not_approved",
                detail=f"PACKAGE_RETENTION_APPLY=true but {APPROVAL_ENV} is not set: every run refuses to delete and"
                " exits 1 until it is",
            )
        due = next_run(datetime.now(UTC), at)
        while True:
            log("schedule_waiting", next_run=due.isoformat(timespec="seconds"), mode="apply" if apply else "dry-run")
            while (left := (due - datetime.now(UTC)).total_seconds()) > 0:
                time.sleep(min(HEARTBEAT_SECONDS, left))
                write_state()
            scheduled_run(apply, timeout)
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
    sched = sub.add_parser("schedule", help="run once a day at PACKAGE_RETENTION_AT (UTC)")
    sched.add_argument("--once", action="store_true", help="run now, once, with PACKAGE_RETENTION_APPLY, and exit")
    sub.add_parser("healthcheck")
    probe = sub.add_parser("backend-settings", help="in Backend's image: write Backend's TTL to a file for the job")
    probe.add_argument("--write", required=True, metavar="FILE")
    args = parser.parse_args(argv)
    if args.command == "healthcheck":
        return healthcheck()
    if args.command == "backend-settings":
        return write_backend_settings(args.write)
    if args.command == "schedule":
        return schedule(args.once)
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
