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
REVIEWER = "skillforge_quarantine_reviewer"       # Backend creates it; the proposal grants it the two decisions
# for the tests only, applied before the proposal: the role has to exist for the proposal's GRANT
ROLES_SQL = (f"DO $r$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{REVIEWER}') THEN "
             f"CREATE ROLE {REVIEWER} NOLOGIN; END IF; END $r$;\n")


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
                role_was_there = setup.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (REVIEWER,)).fetchone() is not None
                setup.execute(ROLES_SQL)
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
            if not role_was_there:                       # a role is cluster-wide: leave the server as it was
                admin.execute(f"DROP ROLE IF EXISTS {REVIEWER}")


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
        self.sqlstate = None
        self.start()

    def run(self) -> None:
        try:
            self.value = self.conn.execute(self.sql).fetchone()[0]
            self.conn.commit()
        except psycopg.Error as exc:
            self.error, self.sqlstate = str(exc), exc.sqlstate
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


FINGERPRINT = "5df4a4ccba21809d"                      # the form of rules_fingerprint(): 16 hex digits
# two findings in one text, as screen_block would report them
QUARANTINE = (
    f"SELECT knowledge.quarantine_content('{HASH}', jsonb_build_array("
    "jsonb_build_object('rule', '{rule}', 'sentence', 0, 'sha256', repeat('1', 64), 'severity', 'high'), "
    "jsonb_build_object('rule', 'second-rule', 'sentence', 2, 'sha256', repeat('2', 64), 'severity', 'low')), "
    f"'{FINGERPRINT}')"
)
CONFIRM = f"SELECT knowledge.confirm_quarantined('{HASH}', 'reviewer-1', 'an attack')"

def release(opened_as: str, fingerprint: str = FINGERPRINT, by: str = "reviewer-2") -> str:
    """The reviewer's call. `opened_as` is the status the reviewer saw when the case was opened."""
    return f"SELECT knowledge.release_quarantined('{HASH}', '{by}', 'a false positive', '{opened_as}', '{fingerprint}')"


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


# ---------------------------------------------------------------------------- (d) two releases of the same text
def findings(conn) -> list:
    return conn.execute("SELECT id, content_hash, chunk_uuid, rule_id, sentence, sentence_sha256, severity, rules_fingerprint, found_at "
                        "FROM knowledge.quarantine_findings ORDER BY id").fetchall()


@pytest.mark.parametrize("confirmed", [False, True], ids=["both opened it as pending", "both opened it as attack"])
def test_two_reviewers_releasing_the_same_text_at_once_only_one_succeeds(connect, confirmed):
    observer = quarantined(connect, confirmed=confirmed)
    opened_as = "attack" if confirmed else "pending"
    found_before = findings(observer)
    first, second = connect(), connect()
    assert one(first, release(opened_as, by="reviewer-2")) == 2

    other = Call(second, release(opened_as, by="reviewer-3"))
    wait_until_blocked(observer, other)
    first.commit()

    value, error = other.result()
    assert value is None and other.sqlstate == "P0001", "refused on purpose: not a deadlock, not a broken constraint"
    assert "changed" in error and "is false_positive now" in error and "reviewer-2" in error
    decisions = (["attack"] if confirmed else []) + ["false_positive"]
    assert state(observer) == {"status": ["false_positive"], "decisions": decisions, "evidence": 0, "chunks": 2, "embeddings": 2}
    assert one(observer, "SELECT count(*) FROM knowledge.quarantine_reviews WHERE decided_by = 'reviewer-3'") == 0
    assert findings(observer) == found_before and len(found_before) == 4, "no finding is added, changed or lost"


# ------------------------------------------------------------------------------------------- (e) the findings
def test_a_finding_is_recorded_for_every_rule_and_every_chunk_that_is_moved(connect):
    observer = quarantined(connect)
    moved = {r[0] for r in observer.execute("SELECT (chunk ->> 'id')::uuid FROM knowledge.chunk_quarantine").fetchall()}
    rows = findings(observer)
    assert {(r[2], r[3], r[4], r[6]) for r in rows} == {(c, "rule-1", 0, "high") for c in moved} | {(c, "second-rule", 2, "low") for c in moved}
    assert len(rows) == 4 and {r[1] for r in rows} == {HASH} and {r[7] for r in rows} == {FINGERPRINT}
    assert one(observer, "SELECT rule FROM knowledge.quarantine_blocks") == "rule-1", "the block keeps the first rule"


def test_the_findings_table_has_no_column_for_text(connect):
    observer = connect(autocommit=True)
    columns = {r[0] for r in observer.execute("SELECT column_name FROM information_schema.columns "
                                              "WHERE table_schema = 'knowledge' AND table_name = 'quarantine_findings'").fetchall()}
    assert columns == {"id", "content_hash", "chunk_uuid", "rule_id", "sentence", "sentence_sha256", "severity", "rules_fingerprint",
                       "found_at"}


GOOD = "jsonb_build_object('rule', 'r', 'sentence', 0, 'sha256', repeat('1', 64), 'severity', 'high')"


@pytest.mark.parametrize(
    ("found", "fingerprint"),
    [("NULL", FINGERPRINT), ("'[]'::jsonb", FINGERPRINT), (GOOD, FINGERPRINT), (f"jsonb_build_array({GOOD})", "not-a-fingerprint"),
     (f"jsonb_build_array({GOOD} - 'rule')", FINGERPRINT), (f"jsonb_build_array({GOOD} - 'sentence')", FINGERPRINT),
     (f"jsonb_build_array({GOOD} - 'sha256')", FINGERPRINT), (f"jsonb_build_array({GOOD} - 'severity')", FINGERPRINT),
     (f"jsonb_build_array({GOOD}, {GOOD} || jsonb_build_object('rule', ' '))", FINGERPRINT)],
    ids=["no findings", "an empty list", "not a list", "a bad fingerprint", "no rule", "no sentence", "no sha256", "no severity",
         "a blank second rule"],
)
def test_a_quarantine_without_complete_findings_moves_nothing(connect, found, fingerprint):
    observer = connect(autocommit=True)
    with pytest.raises(psycopg.Error) as refused:
        observer.execute(f"SELECT knowledge.quarantine_content('{HASH}', {found}, '{fingerprint}')")
    assert refused.value.sqlstate != "42883", "the function must exist with this signature"
    assert state(observer) == {"status": [], "decisions": [], "evidence": 0, "chunks": 2, "embeddings": 2}
    assert findings(observer) == []


def test_findings_cannot_be_changed_or_deleted_and_survive_the_purge(connect):
    observer = quarantined(connect, confirmed=True, age_days=31)
    found = findings(observer)
    for statement in ("UPDATE knowledge.quarantine_findings SET rule_id = 'x'", "DELETE FROM knowledge.quarantine_findings"):
        with pytest.raises(psycopg.Error, match="append only"):
            observer.execute(statement)
    assert one(observer, PURGE) == 2
    assert one(observer, QUARANTINE.format(rule="rule-9")) == 0
    assert findings(observer) == found


@pytest.mark.parametrize("call", [
    "SELECT knowledge.confirm_quarantined('{h}', 'someone', 'why')",
    "SELECT knowledge.release_quarantined('{h}', 'someone', 'why', 'pending', '{f}')",
    "SELECT knowledge.purge_quarantine()",
    "SELECT knowledge.quarantine_content('{h}', '[]'::jsonb, '{f}')",
    "SELECT * FROM knowledge.quarantine_findings",
    ("INSERT INTO knowledge.quarantine_findings (content_hash, chunk_uuid, rule_id, sentence, sentence_sha256, severity, rules_fingerprint) "
     "VALUES ('{h}', gen_random_uuid(), 'r', 0, '{h}', 'low', '{f}')"),
], ids=["confirm", "release", "purge", "quarantine", "read findings", "write findings"])
def test_a_role_without_a_grant_can_do_none_of_it(connect, call):
    observer = quarantined(connect)
    session = connect()
    session.execute(f"CREATE ROLE q_nobody_{uuid.uuid4().hex[:8]} NOLOGIN")
    role = session.execute("SELECT rolname FROM pg_roles WHERE rolname LIKE 'q_nobody_%'").fetchone()[0]
    session.execute(f"GRANT USAGE ON SCHEMA knowledge TO {role}")
    session.execute(f"SET LOCAL ROLE {role}")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        session.execute(call.format(h=HASH, f=FINGERPRINT))
    session.rollback()                                       # the role is gone with the transaction
    assert state(observer)["status"] == ["pending"] and len(findings(observer)) == 4


# --------------------------------------------------------------------------------- (f) the reviewer's role (Backend, 10 December)
def as_reviewer(connect) -> psycopg.Connection:
    session = connect(autocommit=True)
    session.execute(f"SET ROLE {REVIEWER}")
    return session


def test_the_reviewer_role_can_confirm_and_release_and_both_are_in_the_audit(connect):
    observer = quarantined(connect)
    reviewer = as_reviewer(connect)
    reviewer.execute(CONFIRM)
    assert one(reviewer, release("attack")) == 2
    assert state(observer) == {"status": ["false_positive"], "decisions": ["attack", "false_positive"], "evidence": 0,
                               "chunks": 2, "embeddings": 2}
    assert observer.execute("SELECT decided_by FROM knowledge.quarantine_reviews ORDER BY id").fetchall() == [("reviewer-1",), ("reviewer-2",)]


TABLES = ("quarantine_blocks", "quarantine_reviews", "quarantine_findings", "chunk_quarantine", "chunks", "embeddings")


@pytest.mark.parametrize("table", TABLES)
@pytest.mark.parametrize("statement", ["UPDATE knowledge.{t} SET {c} = {c}", "INSERT INTO knowledge.{t} DEFAULT VALUES",
                                       "DELETE FROM knowledge.{t}", "SELECT * FROM knowledge.{t}"],
                         ids=["update", "insert", "delete", "select"])
def test_the_reviewer_role_cannot_touch_a_table_directly(connect, statement, table):
    quarantined(connect)
    column = {"quarantine_blocks": "status", "quarantine_reviews": "reason", "quarantine_findings": "rule_id"}.get(table, "id")   # not an identity column
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        as_reviewer(connect).execute(statement.format(t=table, c=column))


@pytest.mark.parametrize("call", ["SELECT knowledge.purge_quarantine()", "SELECT knowledge.quarantine_content('{h}', '[]'::jsonb, '{f}')"],
                         ids=["purge", "quarantine"])
def test_the_reviewer_role_can_call_nothing_but_the_two_decisions(connect, call):
    quarantined(connect)
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="function"):
        as_reviewer(connect).execute(call.format(h=HASH, f=FINGERPRINT))


@pytest.mark.parametrize("call", [CONFIRM, release("pending")], ids=["confirm", "release"])
def test_another_role_cannot_call_the_two_decisions(connect, call):
    observer = quarantined(connect)
    session = connect()
    role = f"q_other_{uuid.uuid4().hex[:8]}"
    session.execute(f"CREATE ROLE {role} NOLOGIN")
    session.execute(f"GRANT USAGE ON SCHEMA knowledge TO {role}")
    session.execute(f"SET LOCAL ROLE {role}")
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="function"):
        session.execute(call)
    session.rollback()
    assert state(observer)["status"] == ["pending"] and state(observer)["decisions"] == []


def test_only_the_two_decisions_and_the_chunk_trigger_run_with_the_owners_rights_and_their_search_path_is_fixed(connect):
    observer = connect(autocommit=True)
    rows = observer.execute("SELECT p.proname, p.prosecdef, p.proconfig FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                            "WHERE n.nspname = 'knowledge' AND p.proname LIKE '%quarantine%' ORDER BY p.proname").fetchall()
    definer = {name: config for name, is_definer, config in rows if is_definer}
    assert definer == {
        "confirm_quarantined": ["search_path=pg_catalog, knowledge, pg_temp"],
        "release_quarantined": ["search_path=pg_catalog, knowledge, pg_temp"],
        "refuse_quarantined_chunk": ["search_path=knowledge, pg_temp"],       # DevOps, 13 December (#118)
    }


# ------------------------------------------------------------------ (g) a role that writes chunks and has no right on the quarantine tables
TRIGGER = "knowledge.refuse_quarantined_chunk()"
NEW_CHUNK = ("INSERT INTO knowledge.chunks (chunk_id, document_id, chunk_index, text, content_hash, chunk_config, chunk_config_hash) "
             "VALUES (%s, (SELECT id FROM knowledge.documents ORDER BY title LIMIT 1), 5, %s, %s, jsonb_build_object('size', 180, "
             "'overlap', 20, 'splitter', 's', 'pipeline_version', 'test', 'extract_fingerprint', repeat('0', 64)), 'config')")


def as_crawler_like(connect) -> psycopg.Connection:
    """A role like skillforge_crawler: DML on chunks (and SELECT on documents for the key), nothing on the quarantine tables.
    Made inside the session's transaction (and the grants too), so it is gone at the rollback and the cluster keeps no role."""
    session = connect()
    role = f"q_crawler_{uuid.uuid4().hex[:8]}"
    session.execute(f"CREATE ROLE {role} NOLOGIN")
    session.execute(f"GRANT USAGE ON SCHEMA knowledge TO {role}")
    session.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON knowledge.chunks TO {role}")
    session.execute(f"GRANT SELECT ON knowledge.documents TO {role}")
    session.execute(f"SET LOCAL ROLE {role}")
    return session


def test_a_role_with_no_right_on_the_quarantine_tables_can_insert_an_ordinary_chunk(connect):
    quarantined(connect)
    session = as_crawler_like(connect)
    session.execute(NEW_CHUNK, ("example.org-new", "an ordinary sentence", "c" * 64))
    assert one(session, "SELECT count(*) FROM knowledge.chunks WHERE content_hash = '" + "c" * 64 + "'") == 1
    session.rollback()


def test_the_same_role_is_refused_a_quarantined_chunk_with_the_triggers_own_message(connect):
    quarantined(connect)
    session = as_crawler_like(connect)
    with pytest.raises(psycopg.Error, match="is quarantined") as refused:
        session.execute(NEW_CHUNK, ("example.org-blocked", "a flagged sentence", HASH))
    assert refused.value.sqlstate == "P0001", "the trigger's RAISE EXCEPTION, not a missing right"
    session.rollback()


def test_the_same_role_cannot_read_the_block_list_directly(connect):
    quarantined(connect)
    session = as_crawler_like(connect)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        session.execute("SELECT * FROM knowledge.quarantine_blocks")
    session.rollback()


def test_public_cannot_execute_the_chunk_trigger_and_its_owner_owns_the_chunks_table(connect):
    observer = connect(autocommit=True)
    assert one(observer, f"SELECT NOT EXISTS (SELECT 1 FROM pg_proc p, aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a "
                         f"WHERE p.oid = '{TRIGGER}'::regprocedure AND a.grantee = 0)"), "PUBLIC can execute it"
    assert one(observer, f"SELECT (SELECT proowner FROM pg_proc WHERE oid = '{TRIGGER}'::regprocedure) = "
                         "(SELECT relowner FROM pg_class WHERE oid = 'knowledge.chunks'::regclass)")


def test_two_reviewer_sessions_releasing_at_once_still_only_one_succeeds(connect):
    observer = quarantined(connect)
    first, second = connect(), connect()
    for session in (first, second):
        session.execute(f"SET ROLE {REVIEWER}")
        session.commit()
    assert one(first, release("pending")) == 2
    other = Call(second, release("pending", by="reviewer-3"))
    wait_until_blocked(observer, other)
    first.commit()
    value, error = other.result()
    assert value is None and other.sqlstate == "P0001" and "is false_positive now" in error
    assert state(observer)["decisions"] == ["false_positive"]

