"""The proposed database role of the crawler (docs/proposals/de-crawler-role.md): the same rights as devops/scraping/init/db-init.sh, except for
the quarantine tables. The SQL is read from the document and applied on the session's throwaway database inside the test's transaction (the role
goes with the rollback)."""
import re
from pathlib import Path

import pytest
from test_quarantine_concurrency import proposed_sql

PROPOSAL = Path(__file__).resolve().parents[1] / "docs" / "proposals" / "de-crawler-role.md"
ROLE = "skillforge_crawler"
# The role the quarantine proposal grants to, when it grants (version 6 does): created here so that this test works with either version.
REVIEWER_SQL = ("DO $r$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'skillforge_quarantine_reviewer') THEN "
                "CREATE ROLE skillforge_quarantine_reviewer NOLOGIN; END IF; END $r$;")


def role_sql() -> str:
    found = re.search(r"## Proposed SQL\s+```sql\n(.*?)\n```", PROPOSAL.read_text(encoding="utf-8"), re.DOTALL)
    assert found, "the proposal has no SQL block under 'Proposed SQL'"
    return found.group(1)


@pytest.fixture
def crawler(db):
    """The database with the quarantine proposal (so that its tables exist) and then the role. All inside the test's transaction."""
    db.execute(REVIEWER_SQL)
    db.execute(proposed_sql())
    db.execute(role_sql())
    return db


def can(conn, privilege, relation):
    return conn.execute("SELECT has_table_privilege(%s, %s, %s)", (ROLE, relation, privilege)).fetchone()[0]


def knowledge_relations(conn, kind):
    return [r[0] for r in conn.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'knowledge' AND c.relkind = %s "
        "ORDER BY 1", (kind,)).fetchall()]


def quarantine_tables(conn):
    found = [t for t in knowledge_relations(conn, "r") if "quarantine" in t]
    assert {"quarantine_blocks", "quarantine_reviews", "chunk_quarantine"} <= set(found), "the quarantine proposal was not applied"
    return found


def test_the_role_may_read_and_write_every_table_of_knowledge_except_the_quarantine(crawler):
    tables = [t for t in knowledge_relations(crawler, "r") if t not in quarantine_tables(crawler)]
    assert {"sources", "documents", "chunks", "embeddings", "crawl_runs", "source_domains", "active_config"} <= set(tables)
    for table in tables:
        assert all(can(crawler, p, f"knowledge.{table}") for p in ("SELECT", "INSERT", "UPDATE", "DELETE")), table
        assert not any(can(crawler, p, f"knowledge.{table}") for p in ("TRUNCATE", "REFERENCES", "TRIGGER")), table


def test_the_role_has_no_right_at_all_on_a_quarantine_table(crawler):
    for table in quarantine_tables(crawler):
        assert not any(can(crawler, p, f"knowledge.{table}") for p in
                       ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")), table


def test_the_role_may_only_read_the_views(crawler):
    views = knowledge_relations(crawler, "v")
    assert {"knowledge_chunks", "retrievable_chunks", "chunk_provenance"} <= set(views)
    for view in views:
        assert can(crawler, "SELECT", f"knowledge.{view}")
        assert not any(can(crawler, p, f"knowledge.{view}") for p in ("INSERT", "UPDATE", "DELETE")), view


def test_the_role_cannot_run_the_quarantine_functions_or_create_anything(crawler):
    # the four that the proposal takes away from PUBLIC, whatever their arguments are in each version of it
    functions = crawler.execute("SELECT p.oid::regprocedure::text FROM pg_proc p WHERE p.pronamespace = 'knowledge'::regnamespace "
                                "AND p.proname = ANY(%s)",
                                (["quarantine_content", "confirm_quarantined", "release_quarantined", "purge_quarantine"],)).fetchall()
    assert len(functions) == 4
    for (function,) in functions:
        assert not crawler.execute("SELECT has_function_privilege(%s, %s::regprocedure, 'EXECUTE')", (ROLE, function)).fetchone()[0], function
    for schema in ("knowledge", "public"):
        assert not crawler.execute("SELECT has_schema_privilege(%s, %s, 'CREATE')", (ROLE, schema)).fetchone()[0]
    assert crawler.execute("SELECT has_schema_privilege(%s, 'knowledge', 'USAGE')", (ROLE,)).fetchone()[0]


def test_the_role_is_an_ordinary_login_without_a_password_in_the_file(crawler):
    row = crawler.execute("SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls, rolinherit, rolconnlimit, "
                          "rolpassword FROM pg_authid WHERE rolname = %s", (ROLE,)).fetchone()
    assert row == (True, False, False, False, False, False, False, 10, None)
    assert crawler.execute("SELECT count(*) FROM pg_auth_members WHERE member = %s::regrole", (ROLE,)).fetchone()[0] == 0
    assert crawler.execute("SELECT setconfig FROM pg_db_role_setting WHERE setrole = %s::regrole", (ROLE,)).fetchone()[0] == [
        "search_path=knowledge, public"]


def test_the_sql_can_be_run_again_and_gives_the_same_rights(crawler):
    before = crawler.execute("SELECT relname, relacl::text FROM pg_class WHERE relnamespace = 'knowledge'::regnamespace ORDER BY 1").fetchall()
    crawler.execute(role_sql())
    assert crawler.execute("SELECT relname, relacl::text FROM pg_class WHERE relnamespace = 'knowledge'::regnamespace ORDER BY 1").fetchall() == before


def test_the_file_has_no_password_in_it():
    text = PROPOSAL.read_text(encoding="utf-8")
    assert not re.search(r"PASSWORD\s+'", text, re.IGNORECASE) and "PASSWORD :" not in text
