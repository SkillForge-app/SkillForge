"""DE-04/DE-13: the SQL of docs/proposals/de-crawl-requests.md (a proposal: nothing applied), run on a temporary database.

The SQL is read from the proposal itself, so what is tested is what is proposed. Every test gets its own database, created beside the session's
throwaway one (so conftest.py decides how Postgres is found) and dropped afterwards: the project database is never touched. The two roles of the
proposal are created for the tests (DevOps creates them for real) and dropped afterwards if the tests made them.
"""
import hashlib
import re
import uuid
from pathlib import Path

import psycopg
import psycopg.sql
import pytest
from conftest import SCHEMA_FILES
from psycopg.conninfo import make_conninfo

PROPOSAL = Path(__file__).resolve().parents[1] / "docs" / "proposals" / "de-crawl-requests.md"
WORKER, CRAWLER = "skillforge_ai_worker", "skillforge_crawler"
DESIGN_RUN = "6f1c2d3e-4a5b-4c6d-8e7f-90a1b2c3d4e5"


def proposed_sql() -> str:
    found = re.search(r"## Proposed SQL\s+```sql\n(.*?)\n```", PROPOSAL.read_text(encoding="utf-8"), re.DOTALL)
    assert found, "the proposal has no SQL block under 'Proposed SQL'"
    return found.group(1)


@pytest.fixture
def connect(scratch_db_url):
    """A factory of sessions on a database that holds the schema and the proposal."""
    name = f"skillforge_cr_{uuid.uuid4().hex[:8]}"
    opened: list[psycopg.Connection] = []
    made_roles: list[str] = []
    with psycopg.connect(scratch_db_url, autocommit=True) as admin:
        admin.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(name)))
        url = make_conninfo(scratch_db_url, dbname=name)
        try:
            for role in (WORKER, CRAWLER):
                if admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone() is None:
                    admin.execute(f"CREATE ROLE {role} NOLOGIN")
                    made_roles.append(role)
            with psycopg.connect(url, autocommit=True) as setup:
                for sql_file in SCHEMA_FILES:
                    setup.execute(sql_file.read_text(encoding="utf-8"))
                setup.execute(proposed_sql())

            def session(autocommit: bool = False) -> psycopg.Connection:
                conn = psycopg.connect(url, autocommit=autocommit)
                conn.execute("SET lock_timeout = '5s'")          # a claim that waits for a lock fails the test instead of hanging it
                if not autocommit:
                    conn.commit()
                opened.append(conn)
                return conn

            yield session
        finally:
            for conn in opened:
                conn.close()
            admin.execute(psycopg.sql.SQL("DROP DATABASE {} WITH (FORCE)").format(psycopg.sql.Identifier(name)))
            for role in made_roles:                       # a role is cluster-wide: leave the server as it was
                admin.execute(f"DROP ROLE IF EXISTS {role}")


def queue(conn, urls, *, label=None):
    for url in urls:
        conn.execute("INSERT INTO knowledge.crawl_requests (url, design_run_id, label) VALUES (%s, %s, %s)", (url, DESIGN_RUN, label))


def status_of(conn, url):
    return conn.execute("SELECT status, error FROM knowledge.crawl_requests WHERE url = %s ORDER BY requested_at DESC", (url,)).fetchone()


def claim(conn, limit):
    run = conn.execute("INSERT INTO knowledge.crawl_runs (user_agent, pipeline_version) VALUES ('test', 'p1') RETURNING id").fetchone()[0]
    return conn.execute("SELECT request_id, request_url FROM knowledge.claim_crawl_requests(%s, %s)", (run, limit)).fetchall()


def sha(url):
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


# -------------------------------------------------------------------------------------------------------- the table and the worker's role
def test_the_proposal_applies_and_a_new_request_is_queued(connect):
    session = connect(autocommit=True)
    queue(session, ["https://Example.org/Guide/"])
    assert status_of(session, "https://Example.org/Guide/") == ("queued", None)


def test_the_worker_role_can_insert_on_conflict_do_nothing_without_select(connect):
    session = connect()
    session.execute(f"SET LOCAL ROLE {WORKER}")
    insert = ("INSERT INTO knowledge.crawl_requests (url, design_run_id, label, priority) VALUES (%s, %s, 'doc', 0) "
              "ON CONFLICT DO NOTHING")
    first = session.execute(insert, ("https://example.org/a", DESIGN_RUN))
    assert first.rowcount == 1
    second = session.execute(insert, ("https://example.org/a", DESIGN_RUN))
    assert second.rowcount == 0, "the same spelling, while the first is open, is dropped"
    session.rollback()


@pytest.mark.parametrize("statement", [
    "SELECT * FROM knowledge.crawl_requests",
    "UPDATE knowledge.crawl_requests SET status = 'done'",
    "DELETE FROM knowledge.crawl_requests",
    "INSERT INTO knowledge.crawl_requests (url, design_run_id, status) VALUES ('https://example.org/x', gen_random_uuid(), 'done')",
    "SELECT knowledge.claim_crawl_requests(gen_random_uuid(), 1)",
], ids=["select", "update", "delete", "insert of a column it may not write", "claim"])
def test_the_worker_role_can_do_nothing_but_insert_the_four_columns(connect, statement):
    session = connect()
    session.execute(f"SET LOCAL ROLE {WORKER}")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        session.execute(statement)
    session.rollback()


def test_the_crawler_role_can_read_and_mark_the_state_but_not_change_what_was_asked(connect):
    setup = connect(autocommit=True)
    queue(setup, ["https://example.org/a"])
    session = connect()
    session.execute(f"SET LOCAL ROLE {CRAWLER}")
    assert session.execute("SELECT count(*) FROM knowledge.crawl_requests").fetchone()[0] == 1
    session.execute("UPDATE knowledge.crawl_requests SET attempts = attempts")                 # a column it may write
    for statement in ("UPDATE knowledge.crawl_requests SET url = 'https://example.org/b'",
                      "UPDATE knowledge.crawl_requests SET design_run_id = gen_random_uuid()",
                      "DELETE FROM knowledge.crawl_requests"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), session.transaction():
            session.execute(statement)
    session.rollback()


def test_another_role_has_no_right_on_the_table(connect):
    session = connect()
    other = f"cr_other_{uuid.uuid4().hex[:8]}"
    session.execute(f"CREATE ROLE {other} NOLOGIN")
    session.execute(f"GRANT USAGE ON SCHEMA knowledge TO {other}")
    session.execute(f"SET LOCAL ROLE {other}")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        session.execute("SELECT * FROM knowledge.crawl_requests")
    session.rollback()                                       # the role is gone with the transaction


# ------------------------------------------------------------------------------------------------------------------- the same URL twice
def test_the_same_spelling_twice_while_open_is_one_row_and_it_can_be_asked_again_after_the_end(connect):
    session = connect(autocommit=True)
    insert = "INSERT INTO knowledge.crawl_requests (url, design_run_id) VALUES ('https://example.org/a', %s) ON CONFLICT DO NOTHING"
    assert session.execute(insert, (DESIGN_RUN,)).rowcount == 1
    assert session.execute(insert, (DESIGN_RUN,)).rowcount == 0
    session.execute("UPDATE knowledge.crawl_requests SET status = 'done', finished_at = now()")
    assert session.execute(insert, (DESIGN_RUN,)).rowcount == 1
    assert session.execute("SELECT count(*) FROM knowledge.crawl_requests").fetchone()[0] == 2


@pytest.mark.parametrize("url", ["", "ftp://example.org/a", "not a url", "https://example.org/a b", "https://example.org/" + "a" * 2100])
def test_a_url_that_is_not_http_or_is_too_long_is_refused(connect, url):
    session = connect(autocommit=True)
    with pytest.raises(psycopg.errors.CheckViolation):
        queue(session, [url])


# --------------------------------------------------------------------------------------------------------------------------------- the claim
def test_two_sessions_claiming_at_once_get_different_rows_and_the_second_does_not_wait(connect):
    setup = connect(autocommit=True)
    queue(setup, [f"https://example.org/{n}" for n in range(6)])
    first, second = connect(), connect()
    got_first = claim(first, 2)                       # its transaction stays open: its rows stay locked
    got_second = claim(second, 2)                     # SKIP LOCKED: not waiting (lock_timeout is 5 seconds)
    assert len(got_first) == 2 and len(got_second) == 2
    assert {row[0] for row in got_first}.isdisjoint({row[0] for row in got_second})
    first.commit()
    second.commit()
    assert setup.execute("SELECT count(*), count(DISTINCT crawl_run_id) FROM knowledge.crawl_requests WHERE status = 'claimed'").fetchone() == (4, 2)
    assert setup.execute("SELECT count(*) FROM knowledge.crawl_requests WHERE status = 'queued'").fetchone()[0] == 2


def test_the_claim_takes_the_highest_priority_first_and_counts_the_attempt(connect):
    setup = connect(autocommit=True)
    queue(setup, ["https://example.org/low", "https://example.org/high"])
    setup.execute("UPDATE knowledge.crawl_requests SET priority = 5 WHERE url = 'https://example.org/high'")
    (_, url), = claim(setup, 1)
    assert url == "https://example.org/high"
    assert setup.execute("SELECT attempts FROM knowledge.crawl_requests WHERE url = %s", (url,)).fetchone()[0] == 1


def test_the_claim_refuses_a_limit_below_one(connect):
    session = connect(autocommit=True)
    with pytest.raises(psycopg.Error, match="at least 1"):
        claim(session, 0)


# ------------------------------------------------------------------------------------------------------------------------ before the fetch
def settle(conn, request_id, normalised, denied=()):
    return conn.execute("SELECT knowledge.settle_crawl_request(%s, %s, %s)", (request_id, normalised, list(denied))).fetchone()[0]


def test_a_link_on_the_deny_list_ends_denied_and_is_not_fetched(connect):
    session = connect(autocommit=True)
    queue(session, ["https://Example.org/Removed/"])
    (request_id, _), = claim(session, 1)
    canonical = "https://example.org/Removed"
    assert settle(session, request_id, canonical, denied=[sha("https://example.org/other"), sha(canonical)]) == "denied"
    status, error = status_of(session, "https://Example.org/Removed/")
    assert (status, error) == ("denied", "on the deny-list")
    assert session.execute("SELECT url_hash, finished_at IS NOT NULL FROM knowledge.crawl_requests").fetchone() == (sha(canonical), True)


def test_a_request_removed_while_it_waits_in_the_queue_is_denied_when_it_is_taken(connect):
    session = connect(autocommit=True)
    queue(session, ["https://example.org/a", "https://example.org/b"])
    rows = dict((url, rid) for rid, url in claim(session, 2))
    assert settle(session, rows["https://example.org/a"], "https://example.org/a") == "fetch"
    assert settle(session, rows["https://example.org/b"], "https://example.org/b", denied=[sha("https://example.org/b")]) == "denied"
    assert status_of(session, "https://example.org/a")[0] == "claimed"


def test_two_spellings_of_one_page_are_fetched_once(connect):
    session = connect(autocommit=True)
    queue(session, ["https://Example.org/Guide/", "https://example.org/Guide"])        # two strings: two rows
    (first, _), (second, _) = claim(session, 2)
    canonical = "https://example.org/Guide"
    assert settle(session, first, canonical) == "fetch"
    assert settle(session, second, canonical) == "duplicate"
    assert sorted(r[0] for r in session.execute("SELECT status FROM knowledge.crawl_requests").fetchall()) == ["claimed", "done"]
    assert session.execute("SELECT error FROM knowledge.crawl_requests WHERE status = 'done'").fetchone()[0] == "same page as another request"


def test_a_page_fetched_recently_is_not_fetched_again_but_an_old_one_is(connect):
    session = connect(autocommit=True)
    source = session.execute("INSERT INTO knowledge.sources (url, host, source_type) VALUES ('https://example.org/fresh', 'example.org', 'web_page') RETURNING id").fetchone()[0]
    session.execute("INSERT INTO knowledge.documents (source_id, fetched_at, content_hash, pipeline_version, title) "
                    "VALUES (%s, now() - interval '1 day', repeat('a', 64), 'p1', 'Fresh')", (source,))
    old = session.execute("INSERT INTO knowledge.sources (url, host, source_type) VALUES ('https://example.org/old', 'example.org', 'web_page') RETURNING id").fetchone()[0]
    session.execute("INSERT INTO knowledge.documents (source_id, fetched_at, content_hash, pipeline_version, title) "
                    "VALUES (%s, now() - interval '30 days', repeat('b', 64), 'p1', 'Old')", (old,))
    queue(session, ["https://example.org/fresh", "https://example.org/old"])
    rows = dict((url, rid) for rid, url in claim(session, 2))
    assert settle(session, rows["https://example.org/fresh"], "https://example.org/fresh") == "recent"
    assert settle(session, rows["https://example.org/old"], "https://example.org/old") == "fetch"


def test_settling_a_row_that_is_not_claimed_changes_nothing(connect):
    session = connect(autocommit=True)
    queue(session, ["https://example.org/a"])
    request_id = session.execute("SELECT id FROM knowledge.crawl_requests").fetchone()[0]
    assert settle(session, request_id, "https://example.org/a") == "not claimed"
    assert status_of(session, "https://example.org/a") == ("queued", None)


# ------------------------------------------------------------------------------------------------------------------------------ retention
def test_a_claim_whose_crawler_died_goes_back_to_the_queue(connect):
    session = connect(autocommit=True)
    queue(session, ["https://example.org/a", "https://example.org/b"])
    (stale, _), (fresh, _) = claim(session, 2)
    session.execute("UPDATE knowledge.crawl_requests SET claimed_at = now() - interval '7 hours' WHERE id = %s", (stale,))
    assert session.execute("SELECT knowledge.release_stale_crawl_requests()").fetchone()[0] == 1
    assert session.execute("SELECT status FROM knowledge.crawl_requests WHERE id = %s", (stale,)).fetchone()[0] == "queued"
    assert session.execute("SELECT status FROM knowledge.crawl_requests WHERE id = %s", (fresh,)).fetchone()[0] == "claimed"


def test_the_purge_fails_old_queued_requests_and_deletes_old_finished_ones(connect):
    session = connect(autocommit=True)
    queue(session, ["https://example.org/old-queued", "https://example.org/old-done", "https://example.org/new-done", "https://example.org/new"])
    session.execute("UPDATE knowledge.crawl_requests SET requested_at = now() - interval '31 days' WHERE url LIKE '%old-queued'")
    session.execute("UPDATE knowledge.crawl_requests SET status = 'done', finished_at = now() - interval '91 days' WHERE url LIKE '%old-done'")
    session.execute("UPDATE knowledge.crawl_requests SET status = 'done', finished_at = now() - interval '89 days' WHERE url LIKE '%new-done'")
    assert session.execute("SELECT knowledge.purge_crawl_requests()").fetchone()[0] == 1
    left = dict(session.execute("SELECT url, status FROM knowledge.crawl_requests").fetchall())
    assert left == {"https://example.org/old-queued": "failed", "https://example.org/new-done": "done", "https://example.org/new": "queued"}
