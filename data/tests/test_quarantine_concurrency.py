"""Two sessions at once on the quarantine SQL of docs/proposals/de-quarantine-injection-chunks.md (a proposal: nothing applied).

The SQL is read from the document itself, so what is tested is what is proposed. Every test gets its own database, created beside
the session's throwaway one (so conftest.py decides how Postgres is found) and dropped afterwards: the project database is never
touched. The overlap is not left to chance: the first session keeps its transaction open until the second is seen waiting on a lock.
"""
import re
import threading
import time
import uuid
from pathlib import Path

import psycopg
import psycopg.sql
import pytest
from conftest import SCHEMA_FILES
from psycopg.conninfo import make_conninfo

PROPOSAL = Path(__file__).resolve().parents[1] / "docs" / "proposals" / "de-quarantine-injection-chunks.md"
HASH = "a" * 64


def proposed_sql() -> str:
    found = re.search(r"## Proposed SQL\s+```sql\n(.*?)\n```", PROPOSAL.read_text(encoding="utf-8"), re.DOTALL)
    assert found, "the proposal has no SQL block under 'Proposed SQL'"
    return found.group(1)


@pytest.fixture
def connect(scratch_db_url):
    """A factory of sessions on a database that holds the schema, the proposal and one chunk text on two pages."""
    name = f"skillforge_q_{uuid.uuid4().hex[:8]}"
    opened: list[psycopg.Connection] = []
    with psycopg.connect(scratch_db_url, autocommit=True) as admin:
        admin.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(name)))
        url = make_conninfo(scratch_db_url, dbname=name)
        try:
            with psycopg.connect(url, autocommit=True) as setup:
                for sql_file in SCHEMA_FILES:
                    setup.execute(sql_file.read_text(encoding="utf-8"))
                setup.execute(proposed_sql())
                for page in ("one", "two"):
                    _insert_page(setup, page)

            def session(autocommit: bool = False) -> psycopg.Connection:
                conn = psycopg.connect(url, autocommit=autocommit)
                conn.execute("SET lock_timeout = '20s'")          # a test that goes wrong must not hang
                if not autocommit:
                    conn.commit()
                opened.append(conn)
                return conn

            yield session
        finally:
            for conn in opened:
                conn.close()
            admin.execute(psycopg.sql.SQL("DROP DATABASE {} WITH (FORCE)").format(psycopg.sql.Identifier(name)))


def _insert_page(conn, page: str) -> None:
    source = conn.execute(
        "INSERT INTO knowledge.sources (url, host, source_type) VALUES (%s, 'example.org', 'web_page') RETURNING id",
        (f"https://example.org/{page}",),
    ).fetchone()[0]
    document = conn.execute(
        "SELECT knowledge.record_document_version(%s, %s, now(), %s, 'unknown', 'test')",
        (source, uuid.uuid4().hex * 2, page),
    ).fetchone()[0]
    chunk = conn.execute(
        "INSERT INTO knowledge.chunks (chunk_id, document_id, chunk_index, text, content_hash, chunk_config, chunk_config_hash) "
        "VALUES (%s, %s, 0, 'a flagged sentence', %s, jsonb_build_object('size', 180, 'overlap', 20, 'splitter', 's', "
        "'pipeline_version', 'test', 'extract_fingerprint', repeat('0', 64)), 'config') RETURNING id",
        (f"example.org-{page}", document, HASH),
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO knowledge.embeddings (chunk_id, embedding, embedding_model, embedding_version, domains) "
        "VALUES (%s, %s::vector, 'local/BAAI/bge-small-en-v1.5', 'v', ARRAY['technology/ai'])",
        (chunk, "[1" + ",0" * 383 + "]"),
    )


class Call(threading.Thread):
    """One statement and its commit, in another thread. `value` or `error` hold what happened."""

    def __init__(self, conn: psycopg.Connection, sql: str) -> None:
        super().__init__(daemon=True)
        self.conn, self.sql, self.value, self.error = conn, sql, None, None
        self.start()

    def run(self) -> None:
        try:
            self.value = self.conn.execute(self.sql).fetchone()[0]
            self.conn.commit()
        except psycopg.Error as exc:
            self.error = str(exc)
            self.conn.rollback()

    def result(self):
        self.join(30)
        assert not self.is_alive(), "the second session never finished"
        return self.value, self.error


def wait_until_blocked(observer: psycopg.Connection, call: Call) -> None:
    """Return once the call's session waits for a lock. Fails if it finishes without ever waiting."""
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        row = observer.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s",
                               (call.conn.info.backend_pid,)).fetchone()
        if row and row[0] == "Lock":
            return
        assert call.is_alive(), f"the second session did not wait: {call.value!r} {call.error!r}"
        time.sleep(0.02)
    raise AssertionError("the second session was not seen waiting")


def one(conn, sql: str):
    return conn.execute(sql).fetchone()[0]


def state(conn) -> dict:
    return {
        "status": [r[0] for r in conn.execute("SELECT status FROM knowledge.quarantine_blocks").fetchall()],
        "decisions": [r[0] for r in conn.execute("SELECT decision FROM knowledge.quarantine_reviews ORDER BY id").fetchall()],
        "evidence": one(conn, "SELECT count(*) FROM knowledge.chunk_quarantine"),
        "chunks": one(conn, "SELECT count(*) FROM knowledge.chunks"),
        "embeddings": one(conn, "SELECT count(*) FROM knowledge.embeddings"),
    }


QUARANTINE = f"SELECT knowledge.quarantine_content('{HASH}', '{{rule}}')"
CONFIRM = f"SELECT knowledge.confirm_quarantined('{HASH}', 'reviewer-1', 'an attack')"
FINGERPRINT = "5df4a4ccba21809d"                      # the form of rules_fingerprint(): 16 hex digits


def release(opened_as: str, fingerprint: str = FINGERPRINT) -> str:
    """The reviewer's call. `opened_as` is the status the reviewer saw when the case was opened."""
    return f"SELECT knowledge.release_quarantined('{HASH}', 'reviewer-2', 'a false positive', '{opened_as}', '{fingerprint}')"


PURGE = "SELECT knowledge.purge_quarantine()"


def quarantined(connect, *, age_days: int = 0, confirmed: bool = False) -> psycopg.Connection:
    """Quarantine the text and return an autocommit session to look with."""
    observer = connect(autocommit=True)
    assert one(observer, QUARANTINE.format(rule="rule-1")) == 2
    if confirmed:
        observer.execute(CONFIRM)
    if age_days:
        for table in ("quarantine_blocks", "chunk_quarantine"):
            observer.execute(f"UPDATE knowledge.{table} SET quarantined_at = now() - make_interval(days => %s)", (age_days,))
    return observer


# ------------------------------------------------------------------------------------- (a) quarantine twice
def test_two_sessions_quarantining_the_same_text_move_it_once(connect):
    observer, first, second = connect(autocommit=True), connect(), connect()
    assert one(first, QUARANTINE.format(rule="rule-1")) == 2

    other = Call(second, QUARANTINE.format(rule="rule-2"))
    wait_until_blocked(observer, other)
    first.commit()

    assert other.result() == (0, None)
    assert state(observer) == {"status": ["pending"], "decisions": [], "evidence": 2, "chunks": 0, "embeddings": 0}
    assert one(observer, "SELECT rule FROM knowledge.quarantine_blocks") == "rule-1", "the second rule is not recorded"


# ------------------------------------------------------------------------------------- (b) confirm and release
def test_a_release_opened_before_a_confirm_is_refused_and_says_what_changed(connect):
    observer = quarantined(connect)
    first, second = connect(), connect()
    first.execute(CONFIRM)

    other = Call(second, release("pending"))          # the second reviewer opened the case when it was pending
    wait_until_blocked(observer, other)
    first.commit()

    value, error = other.result()
    assert value is None
    assert "changed" in error and "opened as pending" in error and "is attack now" in error and "reviewer-1" in error
    assert state(observer) == {"status": ["attack"], "decisions": ["attack"], "evidence": 2, "chunks": 0, "embeddings": 0}


def test_a_release_opened_after_a_confirm_changes_attack_to_false_positive(connect):
    observer = quarantined(connect, confirmed=True)
    assert one(observer, release("attack")) == 2
    assert state(observer) == {"status": ["false_positive"], "decisions": ["attack", "false_positive"], "evidence": 0,
                               "chunks": 2, "embeddings": 2}


def test_every_release_records_who_why_and_the_rules_fingerprint(connect):
    observer = quarantined(connect)
    assert one(observer, release("pending")) == 2
    row = observer.execute("SELECT decision, decided_by, reason, rules_fingerprint FROM knowledge.quarantine_reviews "
                           "ORDER BY id DESC LIMIT 1").fetchone()
    assert row == ("false_positive", "reviewer-2", "a false positive", FINGERPRINT)


def test_a_release_without_a_real_fingerprint_is_refused_and_changes_nothing(connect):
    observer = quarantined(connect)
    with pytest.raises(psycopg.Error, match="fingerprint"):
        observer.execute(release("pending", fingerprint="not-a-fingerprint"))
    assert state(observer) == {"status": ["pending"], "decisions": [], "evidence": 2, "chunks": 0, "embeddings": 0}


def test_a_release_that_cannot_restore_every_embedding_restores_nothing(connect):
    observer = quarantined(connect, confirmed=True)
    observer.execute("UPDATE knowledge.chunk_quarantine SET embeddings = jsonb_set(embeddings, '{0,embedding}', '\"[1,2]\"') "
                     "WHERE document_id = (SELECT document_id FROM knowledge.chunk_quarantine ORDER BY id DESC LIMIT 1)")
    with pytest.raises(psycopg.Error):
        observer.execute(release("attack"))
    assert state(observer) == {"status": ["attack"], "decisions": ["attack"], "evidence": 2, "chunks": 0, "embeddings": 0}


def test_a_confirm_that_waits_for_a_release_is_refused(connect):
    observer = quarantined(connect)
    first, second = connect(), connect()
    assert one(first, release("pending")) == 2

    other = Call(second, CONFIRM)
    wait_until_blocked(observer, other)
    first.commit()

    value, error = other.result()
    assert value is None and "no pending quarantine" in error
    assert state(observer) == {"status": ["false_positive"], "decisions": ["false_positive"], "evidence": 0, "chunks": 2,
                               "embeddings": 2}


# ------------------------------------------------------------------------------------- (c) purge and release
def test_a_release_that_waits_for_the_purge_of_an_expired_block_is_refused(connect):
    observer = quarantined(connect, age_days=31)
    first, second = connect(), connect()
    assert one(first, PURGE) == 2

    other = Call(second, release("pending"))
    wait_until_blocked(observer, other)
    first.commit()

    value, error = other.result()
    assert value is None and "opened as pending" in error and "is expired_undecided now" in error
    assert state(observer) == {"status": ["expired_undecided"], "decisions": ["expired_undecided"], "evidence": 0,
                               "chunks": 0, "embeddings": 0}


def test_a_purge_that_waits_for_a_release_of_an_expired_block_leaves_it_released(connect):
    observer = quarantined(connect, age_days=31)
    first, second = connect(), connect()
    assert one(first, release("pending")) == 2

    other = Call(second, PURGE)
    wait_until_blocked(observer, other)
    first.commit()

    assert other.result() == (0, None)
    assert state(observer) == {"status": ["false_positive"], "decisions": ["false_positive"], "evidence": 0, "chunks": 2,
                               "embeddings": 2}


def test_a_release_that_waits_for_the_purge_of_an_old_attack_restores_nothing_and_says_so(connect):
    observer = quarantined(connect, confirmed=True, age_days=31)
    first, second = connect(), connect()
    assert one(first, PURGE) == 2                     # evidence deleted, not committed yet

    other = Call(second, release("attack"))
    wait_until_blocked(observer, other)               # it waits for the evidence rows the purge holds
    first.commit()

    # The text was purged first: the block is lifted (a recorded decision), no chunk comes back, the page must be fetched again.
    assert other.result() == (0, None)
    assert state(observer) == {"status": ["false_positive"], "decisions": ["attack", "false_positive"], "evidence": 0,
                               "chunks": 0, "embeddings": 0}


def test_a_purge_during_a_release_waits_and_the_chunks_come_back_with_their_embeddings(connect):
    """Before the fix this was `test_DEFECT_...`: the purge deleted the evidence between the two reads of the release and the
    chunks came back without embeddings. A third session holds the embeddings table, only to stop the release between the two steps.
    """
    observer = quarantined(connect, confirmed=True, age_days=31)
    pause, releasing, purging = connect(), connect(), connect()
    pause.execute("LOCK TABLE knowledge.embeddings IN EXCLUSIVE MODE")
    other = Call(releasing, release("attack"))
    wait_until_blocked(observer, other)               # the chunks are inserted; the embeddings are not
    purge = Call(purging, PURGE)
    wait_until_blocked(observer, purge)               # the purge has to wait for the release
    pause.commit()

    assert other.result() == (2, None)
    assert purge.result() == (0, None), "the evidence was already deleted by the release"
    assert state(observer) == {"status": ["false_positive"], "decisions": ["attack", "false_positive"], "evidence": 0,
                               "chunks": 2, "embeddings": 2}
