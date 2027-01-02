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


@pytest.mark.parametrize("name", ["skill_package_downloaded", "skill_rated"])
def test_a_download_or_a_rating_without_a_platform_is_refused(analytics, name):
    refused(analytics, put, name, "frontend", "api", None, {"request_id": "x", "rating": 5})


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
def test_the_writer_writes_once_and_says_so_when_it_is_asked_again(analytics):
    analytics.execute(sql_under("The writer"))
    call = ("SELECT analytics.record_event(%s, 'skill_rated', 1, '2026-12-01T10:00:00Z', 'frontend', 'api', 'codex', NULL, %s)")
    args = (uuid.uuid4(), Jsonb({"request_id": "x", "rating": 4}))
    assert analytics.execute(call, args).fetchone()[0] is True
    assert analytics.execute(call, args).fetchone()[0] is False, "the same event_id and occurred_at is not written twice"
    assert analytics.execute("SELECT count(*) FROM analytics.events").fetchone()[0] == 1


# ------------------------------------------------------------------------------------------------------------------- deleting a user's events
KEY_A, KEY_B = "a" * 64, "b" * 64


@pytest.fixture
def deletion(analytics):
    """The table, plus Backend's role (made here, in the transaction: DevOps makes it in real life), plus the deletion function of the proposal."""
    analytics.execute("CREATE ROLE skillforge_backend NOLOGIN")
    analytics.execute(sql_under("Deleting a user's events (decision 10)"))
    for key in (KEY_A, KEY_A, KEY_B, None):
        analytics.execute(
            f"INSERT INTO analytics.events (event_id, event_name, schema_version, occurred_at, producer, source, platform, actor_key, properties) "
            f"VALUES (%s, 'skill_rated', 1, {WEEK}, 'backend', 'api', 'codex', %s, %s)", (uuid.uuid4(), key, Jsonb({"request_id": "x", "rating": 4})))
    return analytics


def remaining(conn, key):
    return conn.execute("SELECT count(*) FROM analytics.events WHERE actor_key IS NOT DISTINCT FROM %s", (key,)).fetchone()[0]


def test_the_function_deletes_the_events_of_one_actor_and_says_how_many(deletion):
    assert deletion.execute("SELECT analytics.delete_actor_events(%s)", (KEY_A,)).fetchone()[0] == 2
    assert (remaining(deletion, KEY_A), remaining(deletion, KEY_B), remaining(deletion, None)) == (0, 1, 1)


def test_the_function_deletes_nothing_for_a_key_that_has_no_events(deletion):
    assert deletion.execute("SELECT analytics.delete_actor_events(%s)", ("c" * 64,)).fetchone()[0] == 0
    assert deletion.execute("SELECT count(*) FROM analytics.events").fetchone()[0] == 4


@pytest.mark.parametrize("key", [None, "", "abc", "A" * 64, "a" * 63, "a" * 65, "jane@example.org"])
def test_the_function_refuses_a_key_that_is_not_64_hexadecimal_characters_and_deletes_nothing(deletion, key):
    with pytest.raises(psycopg.errors.InvalidParameterValue), deletion.transaction():
        deletion.execute("SELECT analytics.delete_actor_events(%s)", (key,))
    assert deletion.execute("SELECT count(*) FROM analytics.events").fetchone()[0] == 4


def test_the_backend_role_can_call_it_and_cannot_touch_the_table(deletion):
    deletion.execute("GRANT USAGE ON SCHEMA analytics TO skillforge_backend")
    deletion.execute("SET LOCAL ROLE skillforge_backend")
    assert deletion.execute("SELECT analytics.delete_actor_events(%s)", (KEY_B,)).fetchone()[0] == 1
    with pytest.raises(psycopg.errors.InsufficientPrivilege), deletion.transaction():
        deletion.execute("DELETE FROM analytics.events")
    deletion.execute("RESET ROLE")


def test_another_role_cannot_call_it(deletion):
    deletion.execute("CREATE ROLE analytics_stranger NOLOGIN")
    deletion.execute("GRANT USAGE ON SCHEMA analytics TO analytics_stranger")
    deletion.execute("SET LOCAL ROLE analytics_stranger")
    with pytest.raises(psycopg.errors.InsufficientPrivilege), deletion.transaction():
        deletion.execute("SELECT analytics.delete_actor_events(%s)", (KEY_A,))
    deletion.execute("RESET ROLE")
    assert remaining(deletion, KEY_A) == 2


# ----------------------------------------------------------------------------------------------------------------- the dashboard queries
@pytest.fixture
def week(analytics):
    """Request A asks for two platforms and costs 0.25; B (codex) fails on the budget after a spend of 1.50 (test data, not the budget: that is in ai/core/ops/environments.yaml); C (claude_code) costs 0.10.
    A is downloaded and rated 5 on claude_code, C is rated 3 on claude_code."""
    a = request(analytics, ["claude_code", "codex"], finished="completed", cost="0.250000")
    request(analytics, ["codex"], finished="failed", cost="1.500000", code="budget_exceeded")
    c = request(analytics, ["claude_code"], finished="completed", cost="0.100000")
    put(analytics, "skill_package_downloaded", "frontend", "api", "claude_code", {"request_id": a})
    put(analytics, "skill_rated", "frontend", "api", "claude_code", {"request_id": a, "rating": 5})
    put(analytics, "skill_rated", "frontend", "api", "claude_code", {"request_id": c, "rating": 3})
    return analytics


def dashboard(index: int) -> str:
    queries = statements(sql_under("Weekly dashboard"))
    assert len(queries) == 3, "the proposal has three dashboard queries"
    return queries[index]


def test_the_weekly_query_counts_a_request_for_two_platforms_once_for_each(week):
    rows = {r[1]: r for r in week.execute(dashboard(0)).fetchall()}
    assert set(rows) == {"claude_code", "codex"}
    # columns: week, platform, requests, completed, failed, success_pct, failure_pct, downloads, download_pct, ratings, avg_rating
    assert rows["claude_code"][2:] == (2, 2, 0, Decimal("100.0"), Decimal("0.0"), 1, Decimal("50.0"), 2, Decimal("4.00"))
    assert rows["codex"][2:] == (2, 1, 1, Decimal("50.0"), Decimal("50.0"), 0, Decimal("0.0"), 0, None)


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


def test_the_rating_query_gives_the_distribution_per_platform(week):
    rows = week.execute(dashboard(2)).fetchall()
    assert [(r[1], r[2], r[3]) for r in rows] == [("claude_code", 3, 1), ("claude_code", 5, 1)]
