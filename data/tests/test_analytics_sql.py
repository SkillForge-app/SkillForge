"""DE-12: the SQL of docs/proposals/de-12-analytics-events.md (the table, its checks, `analytics.valid_platforms()`, the writer and the dashboard queries), run.

The SQL is read from the proposal itself, so what is tested is what is proposed. It is applied inside the `db` fixture's transaction, which is rolled back: the
proposal is never applied anywhere, and `db/schema-draft.sql` is not touched (the `crawl_runs` etc. of the schema are not used).
"""
import re
import uuid
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb

PROPOSAL = Path(__file__).resolve().parents[1] / "docs" / "proposals" / "de-12-analytics-events.md"


def sql_under(heading: str) -> str:
    """The first ```sql block after the line that starts with `## <heading>`."""
    text = PROPOSAL.read_text(encoding="utf-8")
    start = re.search(rf"^## {re.escape(heading)}.*$", text, re.MULTILINE)
    assert start, f"no section '{heading}' in the proposal"
    block = re.search(r"```sql\n(.*?)\n```", text[start.end():], re.DOTALL)
    assert block, f"no SQL block under '{heading}'"
    return block.group(1)


def statements(sql: str) -> list[str]:
    return [part.strip().rstrip(";") for part in sql.split(";\n") if re.sub(r"--.*", "", part).strip()]


@pytest.fixture
def analytics(db):
    db.execute(sql_under("Proposed SQL"))
    return db


WEEK = "date_trunc('week', now()) - interval '2 days'"           # inside the last 12 weeks, one week for every event


def put(conn, name, producer, source, platform, properties, *, event_id=None):
    conn.execute(
        f"INSERT INTO analytics.events (event_id, event_name, schema_version, occurred_at, producer, source, platform, properties) "
        f"VALUES (%s, %s, 1, {WEEK}, %s, %s, %s, %s)",
        (event_id or uuid.uuid4(), name, producer, source, platform, Jsonb(properties)))


def request(conn, platforms, *, finished=None, cost=None, code=None):
    """One request: started, then completed or failed. Returns its id."""
    request_id = str(uuid.uuid4())
    base = {"request_id": request_id, "platforms": platforms}
    put(conn, "skill_request_started", "backend", "api", None, base)
    if finished == "completed":
        put(conn, "skill_request_completed", "worker", "worker", None, {**base, **({"cost_usd": cost} if cost else {})})
    if finished == "failed":
        put(conn, "skill_request_failed", "worker", "worker", None,
            {**base, "failure_code": code, **({"cost_usd": cost} if cost else {})})
    return request_id


def refused(conn, call, *args):
    """The statement is refused by a CHECK (and the transaction is kept: it runs in a savepoint)."""
    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
        call(conn, *args)


# ---------------------------------------------------------------------------------------------------------------- the table and its checks
def test_a_request_event_with_platforms_and_no_platform_is_accepted(analytics):
    put(analytics, "skill_request_started", "backend", "api", None, {"request_id": str(uuid.uuid4()), "platforms": ["claude_code", "codex"]})
    assert analytics.execute("SELECT count(*) FROM analytics.events").fetchone()[0] == 1


def test_a_request_event_that_has_a_platform_is_refused(analytics):
    refused(analytics, put, "skill_request_started", "backend", "api", "codex", {"request_id": "x", "platforms": ["codex"]})


@pytest.mark.parametrize("platforms", [[], ["codex", "codex"], ["gemini"], ["codex", "gemini"], "codex", None],
                         ids=["empty", "repeated", "not in the list", "one not in the list", "not an array", "missing"])
def test_a_request_event_with_wrong_platforms_is_refused(analytics, platforms):
    properties = {"request_id": "x"} if platforms is None else {"request_id": "x", "platforms": platforms}
    refused(analytics, put, "skill_request_completed", "worker", "worker", None, properties)


def test_a_download_without_a_platform_is_refused(analytics):
    refused(analytics, put, "skill_package_downloaded", "backend", "api", None, {"skill_id": "x", "skill_version": 1})


def test_a_rating_without_a_platform_is_accepted_because_a_rating_is_of_the_skill_version(analytics):
    put(analytics, "skill_rated", "backend", "api", None, {"skill_id": "x", "skill_version": 1, "rating": 5})
    assert analytics.execute("SELECT platform FROM analytics.events").fetchone()[0] is None


@pytest.mark.parametrize("name", ["skill_package_downloaded", "skill_rated"])
def test_a_download_or_a_rating_with_a_platform_is_accepted(analytics, name):
    put(analytics, name, "frontend", "api", "chatgpt", {"request_id": "x", "rating": 5})
    assert analytics.execute("SELECT platform FROM analytics.events").fetchone()[0] == "chatgpt"


def test_a_platform_not_in_the_list_is_refused(analytics):
    refused(analytics, put, "skill_rated", "frontend", "api", "gemini", {"request_id": "x", "rating": 5})


@pytest.mark.parametrize("platform", ["claude_code", "codex", "chatgpt", "generic"])
def test_the_four_platforms_are_accepted(analytics, platform):
    put(analytics, "skill_package_downloaded", "frontend", "api", platform, {"request_id": "x"})


def test_a_property_that_usually_carries_personal_data_is_refused(analytics):
    refused(analytics, put, "skill_package_downloaded", "frontend", "api", "codex", {"request_id": "x", "email": "jane@example.org"})


def test_valid_platforms_function_on_its_own(analytics):
    ok = "SELECT analytics.valid_platforms(%s)"
    assert analytics.execute(ok, (Jsonb(["codex", "generic"]),)).fetchone()[0] is True
    for wrong in ([], ["codex", "codex"], ["gemini"], [1], "codex", {"a": 1}):
        assert analytics.execute(ok, (Jsonb(wrong),)).fetchone()[0] is False, wrong
    assert analytics.execute("SELECT analytics.valid_platforms(NULL)").fetchone()[0] is False, "NULL would pass a CHECK"


# ---------------------------------------------------------------------------------------------------------------------------- the writer
WRITERS = ("skillforge_backend", "skillforge_worker")
CALL = "SELECT analytics.record_event(%s, 'skill_rated', 1, '2026-12-01T10:00:00Z', 'backend', 'api', 'codex', NULL, %s)"


@pytest.fixture
def writer(analytics):
    """The table plus the two roles of the proposal (made here, in the transaction: DevOps makes them in real life) plus the writer and its grants."""
    for role in WRITERS:
        analytics.execute(f"CREATE ROLE {role} NOLOGIN")
    analytics.execute(sql_under("The writer"))
    return analytics


def rating():
    return uuid.uuid4(), Jsonb({"request_id": "x", "rating": 4})


def test_the_writer_writes_once_and_says_so_when_it_is_asked_again(writer):
    args = rating()
    assert writer.execute(CALL, args).fetchone()[0] is True
    assert writer.execute(CALL, args).fetchone()[0] is False, "the same event_id and occurred_at is not written twice"
    assert writer.execute("SELECT count(*) FROM analytics.events").fetchone()[0] == 1


@pytest.mark.parametrize("role", WRITERS)
def test_a_role_that_is_allowed_writes_the_event_and_the_same_event_twice_is_one_row(writer, role):
    writer.execute(f"SET LOCAL ROLE {role}")
    args = rating()
    assert writer.execute(CALL, args).fetchone()[0] is True
    assert writer.execute(CALL, args).fetchone()[0] is False
    writer.execute("RESET ROLE")
    assert writer.execute("SELECT count(*) FROM analytics.events").fetchone()[0] == 1


@pytest.mark.parametrize("role", WRITERS)
def test_a_role_that_is_allowed_cannot_insert_into_the_table_directly(writer, role):
    writer.execute(f"SET LOCAL ROLE {role}")
    insert = ("INSERT INTO analytics.events (event_id, event_name, schema_version, occurred_at, producer, source, platform, properties) "
              "VALUES (gen_random_uuid(), 'skill_rated', 1, now(), 'backend', 'api', 'codex', '{}')")
    for statement in (insert, "UPDATE analytics.events SET platform = 'codex'", "DELETE FROM analytics.events"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege), writer.transaction():
            writer.execute(statement)
    writer.execute("RESET ROLE")


def test_another_role_cannot_call_the_writer_and_nothing_is_written(writer):
    writer.execute("CREATE ROLE analytics_stranger NOLOGIN")
    writer.execute("GRANT USAGE ON SCHEMA analytics TO analytics_stranger")
    writer.execute("SET LOCAL ROLE analytics_stranger")
    with pytest.raises(psycopg.errors.InsufficientPrivilege), writer.transaction():
        writer.execute(CALL, rating())
    writer.execute("RESET ROLE")
    assert writer.execute("SELECT count(*) FROM analytics.events").fetchone()[0] == 0


def test_the_writer_is_security_definer_with_a_fixed_search_path(writer):
    definer, config = writer.execute("SELECT prosecdef, proconfig FROM pg_proc WHERE proname = 'record_event'").fetchone()
    assert definer is True and config == ["search_path=analytics, pg_temp"]


def test_public_has_no_right_to_call_the_writer(writer):
    """No entry of the function's ACL is for PUBLIC (grantee 0)."""
    assert writer.execute("SELECT NOT EXISTS (SELECT 1 FROM pg_proc p, aclexplode(p.proacl) a WHERE p.proname = 'record_event' AND a.grantee = 0)").fetchone()[0] is True


# ----------------------------------------------------------------------------------------------------------------- the dashboard queries
@pytest.fixture
def week(analytics):
    """Request A asks for two platforms and costs 0.25; B (codex) fails on the budget after a spend of 1.50 (test data, not the budget: that is in ai/core/ops/environments.yaml); C (claude_code) costs 0.10.
    A is downloaded on claude_code and rated 5 (with a platform); C is rated 3 (without one: a rating is of the skill version)."""
    a = request(analytics, ["claude_code", "codex"], finished="completed", cost="0.250000")
    request(analytics, ["codex"], finished="failed", cost="1.500000", code="budget_exceeded")
    c = request(analytics, ["claude_code"], finished="completed", cost="0.100000")
    skill = {"skill_id": str(uuid.uuid4()), "skill_version": 1}
    put(analytics, "skill_package_downloaded", "backend", "api", "claude_code", {**skill, "request_id": a})
    put(analytics, "skill_rated", "backend", "api", "claude_code", {**skill, "request_id": a, "rating": 5})
    put(analytics, "skill_rated", "backend", "api", None, {**skill, "request_id": c, "rating": 3})
    return analytics


def dashboard(index: int) -> str:
    queries = statements(sql_under("Weekly dashboard"))
    assert len(queries) == 3, "the proposal has three dashboard queries"
    return queries[index]


def test_the_weekly_query_counts_a_request_for_two_platforms_once_for_each(week):
    rows = {r[1]: r for r in week.execute(dashboard(0)).fetchall()}
    assert set(rows) == {"claude_code", "codex"}
    # columns: week, platform, requests, completed, failed, success_pct, failure_pct, downloads, download_pct
    assert rows["claude_code"][2:] == (2, 2, 0, Decimal("100.0"), Decimal("0.0"), 1, Decimal("50.0"))
    assert rows["codex"][2:] == (2, 1, 1, Decimal("50.0"), Decimal("50.0"), 0, Decimal("0.0"))


def test_the_cost_query_does_not_count_a_request_cost_once_per_platform(week):
    (_, completed, total, average, spent), = week.execute(dashboard(1)).fetchall()
    assert completed == 2                                   # A and C: A counted once although it has two platforms
    assert total == Decimal("0.350000"), "0.25 + 0.10; counted per platform it would be 0.60"
    assert average == Decimal("0.175000")
    assert spent == Decimal("1.500000"), "the spend of the budget_exceeded failure"


def test_the_cost_query_leaves_out_a_completed_request_with_no_price(analytics):
    request(analytics, ["codex"], finished="completed", cost="0.400000")
    request(analytics, ["codex"], finished="completed")                              # the price was not known: no cost_usd
    (_, completed, total, average, _), = analytics.execute(dashboard(1)).fetchall()
    assert (completed, total, average) == (2, Decimal("0.400000"), Decimal("0.400000"))


def test_the_rating_query_gives_the_distribution_and_the_average_per_week_not_per_platform(week):
    rows = week.execute(dashboard(2)).fetchall()
    assert [(r[1], r[2], r[3]) for r in rows] == [(3, 1, Decimal("4.00")), (5, 1, Decimal("4.00"))], "a rating with no platform is counted"
