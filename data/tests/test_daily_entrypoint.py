"""DE-14: the command line entry point `python -m skillforge_data.daily`, which runs the storage job, the daily jobs (retention) and the checks.

The command opens its own connections and commits, so every test gets a database of its own (created and dropped here, never the real one).
The object store is in memory: `S3Storage.from_env` is replaced, except where the test is about a missing configuration.
"""
import json
import logging
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import psycopg.sql
import pytest
from psycopg.conninfo import conninfo_to_dict

from skillforge_data.storage import BUCKET_CLEAN, BUCKET_RAW, MemoryStorage
from skillforge_data.storage.s3 import S3Storage

DATA_DIR = Path(__file__).resolve().parents[1]
DAY = timedelta(days=1)
NOTHING_TO_DO = {"raw_expired": 0, "rows_cleared": 0, "orphans_deleted": 0}


def daily():
    from skillforge_data import daily as module

    return module


@pytest.fixture
def url(scratch_db_url):
    """A database for one test only, with the schema committed."""
    from conftest import SCHEMA_FILES

    name = f"skillforge_test_cli_{uuid.uuid4().hex[:8]}"
    params = conninfo_to_dict(scratch_db_url)
    with psycopg.connect(scratch_db_url, autocommit=True) as admin:
        admin.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(name)))
        new = f"postgresql://{params['user']}:{params['password']}@{params['host']}:{params['port']}/{name}"
        try:
            with psycopg.connect(new, autocommit=True) as setup:
                for sql_file in SCHEMA_FILES:
                    setup.execute(sql_file.read_text(encoding="utf-8"))
            yield new
        finally:
            admin.execute(psycopg.sql.SQL("DROP DATABASE {} WITH (FORCE)").format(psycopg.sql.Identifier(name)))


class Store(MemoryStorage):
    """Records the calls that would change the store."""

    def __init__(self, clock):
        super().__init__(clock=clock)
        self.deleted = []

    def delete(self, bucket, key):
        self.deleted.append((bucket, key))
        super().delete(bucket, key)

    def keys(self):
        return sorted((bucket, o.key) for bucket in (BUCKET_RAW, BUCKET_CLEAN) for o in self.list(bucket))


@pytest.fixture
def store(monkeypatch):
    storage = Store(clock=lambda: datetime.now(UTC) - 40 * DAY)      # every object is 40 days old
    monkeypatch.setattr(S3Storage, "from_env", classmethod(lambda cls, env=None: storage))
    return storage


@pytest.fixture
def env(url, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", url)
    return url


def seed(url, store):
    """One expired raw page of a current document, one superseded document of 120 days, one orphan, one crawl run of 400 days."""
    store.put(BUCKET_RAW, "x.org/aa/current.html", b"raw of the current document")
    store.put(BUCKET_RAW, "x.org/bb/superseded.html", b"raw of the old document")
    store.put(BUCKET_CLEAN, "ffffffff-ffff-ffff-ffff-ffffffffffff/f.txt", b"orphan")
    with psycopg.connect(url, autocommit=True) as conn:
        for n, current, age, key in ((1, True, 1, "x.org/aa/current.html"), (2, False, 120, "x.org/bb/superseded.html")):
            source = conn.execute("INSERT INTO knowledge.sources (url, host, source_type) VALUES (%s, 'x.org', 'web_page') RETURNING id",
                                  (f"https://x.org/{n}",)).fetchone()[0]
            conn.execute(
                "INSERT INTO knowledge.documents (source_id, fetched_at, content_hash, pipeline_version, title, is_current, "
                "raw_object_key) VALUES (%s, now() - %s, %s, 'p1', 'T', %s, %s)", (source, age * DAY, f"{n:064x}", current, key))
        conn.execute(
            "INSERT INTO knowledge.crawl_runs (started_at, finished_at, status, user_agent, pipeline_version, pages_fetched) "
            "VALUES (now() - %s, now() - %s, 'succeeded', 'ua', 'p1', 1)", (400 * DAY, 400 * DAY))


def snapshot(url):
    with psycopg.connect(url, autocommit=True) as conn:
        return (conn.execute("SELECT content_hash, is_current, raw_object_key, raw_deleted_at FROM knowledge.documents "
                             "ORDER BY content_hash").fetchall(),
                conn.execute("SELECT count(*) FROM knowledge.crawl_runs").fetchone()[0])


def run(caplog, *argv):
    """Run the command in this process; returns (exit code, {step: the fields of its one log line})."""
    caplog.clear()
    with caplog.at_level(logging.INFO):
        code = daily().main(list(argv))
    lines = [json.loads(r.getMessage()) for r in caplog.records if r.name == "skillforge.data.daily" and r.getMessage().startswith("{")]
    steps = [x for x in lines if x["event"] == "daily.step"]
    assert len({x["step"] for x in steps}) == len(steps), "one line for each step"
    return code, {x["step"]: x for x in steps}


def counts(line):
    return {k: line[k] for k in ("raw_expired", "rows_cleared", "orphans_deleted", "documents_deleted", "crawl_runs_deleted",
                                 "objects_deleted") if k in line}


# ------------------------------------------------------------------------------------------------ dry run and apply
def test_without_apply_nothing_is_deleted(env, store, caplog):
    seed(env, store)
    before, objects = snapshot(env), store.keys()
    code, steps = run(caplog)
    assert code == 0
    assert snapshot(env) == before and store.keys() == objects and store.deleted == []
    assert [steps[s]["mode"] for s in ("storage", "retention")] == ["dry-run", "dry-run"]
    assert steps["storage"]["raw_expired"] == 2


def test_with_apply_the_rows_and_objects_are_deleted_and_committed(env, store, caplog):
    seed(env, store)
    code, steps = run(caplog, "--apply")
    assert code == 0
    documents, runs = snapshot(env)                      # read from another connection: only committed data is seen
    assert [(d[1], d[2]) for d in documents] == [(True, None)] and runs == 0
    assert store.keys() == []
    assert counts(steps["storage"]) == {"raw_expired": 2, "rows_cleared": 2, "orphans_deleted": 1}
    assert counts(steps["retention"]) == {**NOTHING_TO_DO, "documents_deleted": 1, "crawl_runs_deleted": 1, "objects_deleted": 0}


@pytest.mark.parametrize("selected", [(), ("--retention",), ("--storage",)])
def test_the_dry_run_reports_the_same_counts_as_the_apply_that_follows(env, store, caplog, selected):
    seed(env, store)
    code_dry, dry = run(caplog, *selected)
    code_apply, applied = run(caplog, *selected, "--apply")
    assert code_dry == code_apply == 0
    assert {s: counts(x) for s, x in dry.items()} == {s: counts(x) for s, x in applied.items()}


# ------------------------------------------------------------------------------------------------ the dry run says so
NO_SERVER = "postgresql://skillforge:x@127.0.0.1:1/skillforge"       # nothing listens there: no database is needed here


def messages(caplog, *argv):
    caplog.clear()
    with caplog.at_level(logging.INFO):
        daily().main(list(argv))
    return [r.getMessage() for r in caplog.records]


@pytest.mark.parametrize("argv", [(), ("--storage",), ("--retention",)])
def test_a_dry_run_says_before_anything_else_that_its_changes_are_rolled_back(store, caplog, monkeypatch, argv):
    monkeypatch.setenv("DATABASE_URL", NO_SERVER)
    first = messages(caplog, *argv)[0]
    assert first.startswith("DRY RUN") and "rolled back" in first and "cleared the key" in first


@pytest.mark.parametrize("argv", [("--apply",), ("--checks",)])
def test_a_run_that_rolls_nothing_back_does_not_say_dry_run(store, caplog, monkeypatch, argv):
    monkeypatch.setenv("DATABASE_URL", NO_SERVER)
    assert not any("DRY RUN" in m for m in messages(caplog, *argv))


# ------------------------------------------------------------------------------------------------ choosing the steps
def test_with_no_step_option_all_three_run_in_order(env, store, caplog):
    code, steps = run(caplog)
    assert code == 0 and list(steps) == ["storage", "retention", "checks"]


def test_storage_alone_leaves_the_retention_rules_alone(env, store, caplog):
    seed(env, store)
    code, steps = run(caplog, "--storage", "--apply")
    assert code == 0 and list(steps) == ["storage"]
    documents, runs = snapshot(env)
    assert len(documents) == 2 and runs == 1


def test_retention_alone_runs_run_daily_jobs(env, store, caplog):
    seed(env, store)
    code, steps = run(caplog, "--retention", "--apply")
    assert code == 0 and list(steps) == ["retention"]
    assert counts(steps["retention"]) == {"raw_expired": 2, "rows_cleared": 2, "orphans_deleted": 1, "documents_deleted": 1,
                                          "crawl_runs_deleted": 1, "objects_deleted": 0}


def test_checks_alone_need_no_object_store_and_delete_nothing(env, caplog, monkeypatch):
    for name in ("S3_ENDPOINT", "S3_ACCESS_KEY", "S3_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    code, steps = run(caplog, "--checks", "--apply")
    assert code == 0, "an alert is a finding, not a failure of the job"
    assert list(steps) == ["checks"] and steps["checks"]["checks_run"] == 7
    assert steps["checks"]["alerts"] == 1 and steps["checks"]["critical"] == 1      # an empty database: no_recent_success
    assert any("monitoring.alert" in r.getMessage() for r in caplog.records)


def test_every_step_line_has_its_time(env, store, caplog):
    _code, steps = run(caplog)
    for line in steps.values():
        assert line["seconds"] >= 0 and datetime.fromisoformat(line["started_at"]).tzinfo is not None and line["ok"] is True


# ------------------------------------------------------------------------------------------------ failures
def test_an_object_that_cannot_be_deleted_gives_a_non_zero_exit_code(env, store, caplog, monkeypatch):
    seed(env, store)

    def refuse(bucket, key):
        raise ConnectionError("storage down")

    monkeypatch.setattr(store, "delete", refuse)
    code, steps = run(caplog, "--apply")
    assert code == 1
    assert steps["storage"]["ok"] is False and "storage down" in steps["storage"]["errors"][0]
    assert list(steps) == ["storage", "retention", "checks"]


@pytest.mark.parametrize("apply", [(), ("--apply",)])
def test_a_step_that_crashes_does_not_stop_the_others(env, store, caplog, monkeypatch, apply):
    seed(env, store)
    before = snapshot(env)

    def broken(bucket, prefix=""):
        raise ConnectionError("cannot list")

    monkeypatch.setattr(store, "list", broken)
    code, steps = run(caplog, *apply)
    assert code == 1
    assert [steps[s]["ok"] for s in ("storage", "retention", "checks")] == [False, False, True]
    assert steps["storage"]["error"] == "ConnectionError: cannot list"
    assert snapshot(env) == before


def test_a_missing_object_store_configuration_fails_the_deleting_steps_only(env, caplog, monkeypatch):
    for name in ("S3_ENDPOINT", "S3_ACCESS_KEY", "S3_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    code, steps = run(caplog, "--apply")
    assert code == 1
    assert [steps[s]["ok"] for s in ("storage", "retention", "checks")] == [False, False, True]
    assert "S3_ENDPOINT" in steps["storage"]["error"]


def test_a_check_that_crashes_gives_a_non_zero_exit_code(env, caplog):
    with psycopg.connect(env, autocommit=True) as conn:
        conn.execute("ALTER TABLE knowledge.crawl_runs RENAME COLUMN pages_failed TO renamed")
    code, steps = run(caplog, "--checks")
    assert code == 1 and steps["checks"]["ok"] is False and steps["checks"]["crashed_checks"] > 0


def test_without_database_url_nothing_runs(caplog, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    code, steps = run(caplog, "--apply")
    assert code == 1 and steps == {}
    assert "DATABASE_URL" in caplog.text


def test_an_unreachable_database_fails_and_the_password_is_not_logged(store, caplog, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://skillforge:s3cretpassword@127.0.0.1:1/skillforge")
    code, steps = run(caplog)
    assert code == 1 and [x["ok"] for x in steps.values()] == [False, False, False]
    assert "s3cretpassword" not in caplog.text


def test_the_sqlalchemy_form_of_the_url_is_accepted(env, caplog, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", env.replace("postgresql://", "postgresql+psycopg://"))
    code, _steps = run(caplog, "--checks")
    assert code == 0


# ------------------------------------------------------------------------------------------------ the command itself
def command(*argv, env_changes):
    environment = {**os.environ, **env_changes}
    return subprocess.run([sys.executable, "-m", "skillforge_data.daily", *argv], cwd=DATA_DIR, env=environment,
                          capture_output=True, text=True, timeout=120, check=False)


def test_the_module_runs_from_the_command_line_and_prints_the_step_line(url):
    done = command("--checks", env_changes={"DATABASE_URL": url})
    assert done.returncode == 0, done.stderr
    assert '"event": "daily.step"' in done.stderr and '"step": "checks"' in done.stderr


def test_the_command_line_returns_non_zero_without_a_database_url():
    done = command("--checks", env_changes={"DATABASE_URL": ""})
    assert done.returncode == 1 and "DATABASE_URL" in done.stderr
