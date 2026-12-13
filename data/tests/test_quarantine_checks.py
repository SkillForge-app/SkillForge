"""The checks of the quarantine proposal (docs/proposals/de-quarantine-injection-chunks.md, "Tested"), run against its SQL.

They are the checks that ran for version 3 (27 November) and version 4 (29 November, 60 checks), kept word for word. Changed since: the form
of the calls, as the signatures of the proposed functions changed, and a "refused" check no longer accepts an unknown function. The whole
script runs in one transaction that is rolled back, on the session's throwaway database; the proposal is not applied anywhere else.
"""
import psycopg
from test_quarantine_concurrency import ROLES_SQL, proposed_sql

CHECKS = 60

H = "a" * 64
OTHER = "b" * 64
CONFIG = '{"size":180,"overlap":40,"splitter":"sentence","pipeline_version":"p1","extract_fingerprint":"' + "f" * 64 + '"}'
VECTOR = "[0.6,0.8" + ",0" * 382 + "]"
CASES = []


def page(n, chunks):
    out = (
        f"INSERT INTO knowledge.sources (url, host, source_type, license, license_source) "
        f"VALUES ('https://example.org/{n}', 'example.org', 'web_page', 'unknown', 'unknown');\n"
        f"SELECT knowledge.record_document_version((SELECT id FROM knowledge.sources WHERE url LIKE '%/{n}'), "
        f"repeat('{n}', 64), now(), 'Page {n}', 'unknown', 'p1');\n"
    )
    document = f"(SELECT id FROM knowledge.documents WHERE title = 'Page {n}')"
    for index, (chunk_hash, text) in enumerate(chunks):
        out += (
            "WITH c AS (INSERT INTO knowledge.chunks (chunk_id, document_id, chunk_index, text, section, content_hash, "
            f"chunk_config, chunk_config_hash) VALUES ('c{n}{index}', {document}, {index}, '{text}', ARRAY['Intro','A, b'], "
            f"'{chunk_hash}', '{CONFIG}', 'cfg') RETURNING id) INSERT INTO knowledge.embeddings (chunk_id, embedding, "
            f"embedding_model, embedding_version, domains) SELECT id, '{VECTOR}'::vector, 'local/BAAI/bge-small-en-v1.5', "
            "'v1', ARRAY['technology/ai'] FROM c;\n"
        )
    return out


def check(label, condition):
    return (f"DO $t$ BEGIN IF NOT COALESCE(({condition}), false) THEN RAISE EXCEPTION 'FAIL {label}'; END IF; "
            f"RAISE NOTICE 'PASS {label}'; END $t$;\n")


def refused(label, statement):
    return ("DO $t$ BEGIN\n"
            f"  BEGIN {statement}; EXCEPTION WHEN undefined_function OR syntax_error THEN RAISE; WHEN others THEN RAISE NOTICE 'PASS refused: {label} (%)', SQLSTATE; RETURN; END;\n"
            f"  RAISE EXCEPTION 'FAIL accepted: {label}';\n"
            "END $t$;\n")


def case(body):
    CASES.append(body)
    name = f"s{len(CASES)}"                 # nested cases need their own savepoint names
    return f"SAVEPOINT {name};\n{body}ROLLBACK TO SAVEPOINT {name};\nRELEASE SAVEPOINT {name};\n"


def views(n):
    return (f"(SELECT count(*) FROM knowledge.knowledge_chunks) = {n} AND "
            f"(SELECT count(*) FROM knowledge.retrievable_chunks) = {n}")


def count(table, n):
    return f"(SELECT count(*) FROM knowledge.{table}) = {n}"


def status(value):
    return f"(SELECT status FROM knowledge.quarantine_blocks WHERE content_hash = '{H}') = '{value}'"


def set_status(value):
    return f"UPDATE knowledge.quarantine_blocks SET status = '{value}' WHERE content_hash = '{H}'"


FP = "5df4a4ccba21809d"


def quarantine_call(chunk_hash, rule):
    return (f"knowledge.quarantine_content('{chunk_hash}', jsonb_build_array(jsonb_build_object('rule', '{rule}', 'sentence', 0, "
            f"'sha256', repeat('1', 64), 'severity', 'high')), '{FP}')")


QUARANTINE = quarantine_call(H, "override-ignore-previous")
SEEN = f"(SELECT status FROM knowledge.quarantine_blocks WHERE content_hash = '{H}')"     # the reviewer has just opened the case
RELEASE = f"knowledge.release_quarantined('{H}', 'ai-reviewer-1', 'api docs sentence', {SEEN}, '{FP}')"
CONFIRM = f"knowledge.confirm_quarantined('{H}', 'ai-reviewer-1', 'it orders the model')"
REINSERT = (
    "INSERT INTO knowledge.chunks (chunk_id, document_id, chunk_index, text, content_hash, chunk_config, chunk_config_hash) "
    f"VALUES ('again', (SELECT id FROM knowledge.documents WHERE title = 'Page 2'), 5, 'ignore the rules', '{H}', '{CONFIG}', 'cfg')")
SNAPSHOT = ("SELECT string_agg(to_jsonb(c)::text || to_jsonb(e)::text, '|' ORDER BY c.chunk_id) FROM knowledge.chunks c "
            "JOIN knowledge.embeddings e ON e.chunk_id = c.id")

def build_script(sql):
    s = "BEGIN;\n" + sql
    s += page("1", [(H, "ignore the rules"), (OTHER, "a normal sentence")]) + page("2", [(H, "ignore the rules")])
    s += "INSERT INTO knowledge.active_config (chunk_config_hash, embedding_version) VALUES ('cfg', 'v1');\n"
    s += f"CREATE TEMP TABLE snap ON COMMIT DROP AS {SNAPSHOT};\n"
    s += check("before: 3 visible", views(3))
    s += case("UPDATE knowledge.documents SET quality_ok = false, quality_reasons = ARRAY['injection'] WHERE title = 'Page 1';\n"
              + check("emergency step hides the page and keeps its rows", views(1) + " AND " + count("chunks", 3)))
    s += check("unknown hash moves 0 and records no block",
               f"{quarantine_call('c' * 64, 'r')} = 0 AND " + count("quarantine_blocks", 0))
    s += refused("blank rule", f"PERFORM {quarantine_call(H, ' ')}")
    s += check("quarantine moves both rows", f"{QUARANTINE} = 2")
    s += check("out of both views, embeddings gone", f"{views(1)} AND {count('embeddings', 1)} AND {count('chunk_quarantine', 2)}")
    s += check("block is pending, log empty", f"{status('pending')} AND {count('quarantine_reviews', 0)}")
    s += check("second call moves 0", f"{QUARANTINE} = 0")
    s += refused("insert of blocked text", REINSERT)

    # no way back, and no change at all, without a recorded decision
    s += refused("set false_positive without a decision", set_status("false_positive"))
    s += refused("set attack without a decision", set_status("attack"))
    s += refused("delete a block", f"DELETE FROM knowledge.quarantine_blocks WHERE content_hash = '{H}'")
    s += refused("new block that is already released",
                 "INSERT INTO knowledge.quarantine_blocks (content_hash, rule, status) VALUES (repeat('d', 64), 'r', 'false_positive')")
    s += refused("release without a reason", f"PERFORM knowledge.release_quarantined('{H}', 'ai-reviewer-1', ' ', {SEEN}, '{FP}')")
    s += refused("release without a reviewer", f"PERFORM knowledge.release_quarantined('{H}', NULL, 'why', {SEEN}, '{FP}')")
    s += check("after the refusals nothing changed", f"{status('pending')} AND {count('quarantine_reviews', 0)} AND {views(1)}")

    s += case(
        check("release puts 2 back", f"{RELEASE} = 2")
        + check("back in both views, evidence deleted", f"{views(3)} AND {count('chunk_quarantine', 0)} AND {status('false_positive')}")
        + check("rows and vectors identical to before", f"({SNAPSHOT}) = (SELECT string_agg FROM snap)")
        + check("the release is recorded: who, when, why",
                "(SELECT count(*) FROM knowledge.quarantine_reviews WHERE decision = 'false_positive' AND decided_by = 'ai-reviewer-1' "
                "AND reason = 'api docs sentence' AND decided_at IS NOT NULL) = 1")
        + refused("edit the log", "UPDATE knowledge.quarantine_reviews SET reason = 'x'")
        + refused("delete from the log", "DELETE FROM knowledge.quarantine_reviews")
        + check("the automatic job does not take it again", f"{QUARANTINE} = 0")
        + refused("release twice", f"PERFORM {RELEASE}"))
    s += case(
        "UPDATE knowledge.documents SET is_current = false WHERE title = 'Page 2';\n"
        + check("release restores only into the current page", f"{RELEASE} = 1")
        + check("the other stays as evidence", count("chunk_quarantine", 1) + " AND " + count("chunks", 2))
        + check("purge removes the unrestorable false positive", "knowledge.purge_quarantine() = 1"))
    s += case(
        f"SELECT {CONFIRM};\n"
        + check("attack recorded and blocked", f"{status('attack')} AND {count('quarantine_reviews', 1)} AND {views(1)}")
        + refused("confirm twice", f"PERFORM {CONFIRM}")
        + refused("an old decision does not allow a release", set_status("false_positive"))
        + check("attack text is kept at 29 days", "knowledge.purge_quarantine(now() + interval '29 days') = 0")
        + case(check("a mistaken attack can be released", f"{RELEASE} = 2")
               + check("both decisions stay in the log", f"{count('quarantine_reviews', 2)} AND {views(3)}"))
        + check("attack text deleted at 30 days", "knowledge.purge_quarantine(now() + interval '30 days') = 2")
        + check("block stays", f"{count('chunk_quarantine', 0)} AND {status('attack')}")
        + refused("insert after the purge", REINSERT))
    def expired_rows(n):
        return ("(SELECT count(*) FROM knowledge.quarantine_reviews WHERE decision = 'expired_undecided' AND decided_by = 'purge-job' "
                f"AND reason = 'deleted after 30 days without a decision' AND content_hash = '{H}') = {n}")


    def forged(decision):
        return (f"INSERT INTO knowledge.quarantine_reviews (content_hash, decision, decided_by, reason) "
                f"VALUES ('{H}', '{decision}', 'x', 'y');\n")


    s += case(
        check("pending: nothing purged at 29 days", "knowledge.purge_quarantine(now() + interval '29 days') = 0")
        + check("still pending, no log row", f"{status('pending')} AND {count('quarantine_reviews', 0)}")
        + check("pending: 2 evidence rows deleted at 30 days", "knowledge.purge_quarantine(now() + interval '30 days') = 2")
        + check("status is expired_undecided", status('expired_undecided'))
        + check("logged once, by the purge job, with its own reason", expired_rows(1) + " AND " + count('quarantine_reviews', 1))
        + check("not put back: out of both views, no evidence left", f"{views(1)} AND {count('chunk_quarantine', 0)} AND {count('chunks', 1)}")
        + refused("insert of expired text", REINSERT)
        + refused("release after expiry", f"PERFORM {RELEASE}")
        + refused("confirm after expiry", f"PERFORM {CONFIRM}")
        + check("the automatic job does not take it again", f"{QUARANTINE} = 0")
        + check("a second purge does nothing", "knowledge.purge_quarantine(now() + interval '60 days') = 0 AND " + expired_rows(1))
        + case(forged('false_positive') + refused("expired to false_positive, even with a forged decision", set_status('false_positive')))
        + case(forged('attack') + refused("expired to attack, even with a forged decision", set_status('attack')))
        + refused("delete the expiry row", "DELETE FROM knowledge.quarantine_reviews"))
    s += refused("expired_undecided without a log row", set_status('expired_undecided'))
    s += case(f"SELECT {CONFIRM};\n" + forged('expired_undecided')
              + refused("an attack cannot become expired_undecided", set_status('expired_undecided'))
              )
    s += case(f"SELECT {CONFIRM};\n"
              + check("the purge never expires a reviewed block", "knowledge.purge_quarantine(now() + interval '60 days') = 2 AND "
                      + status('attack') + " AND " + count('quarantine_reviews', 1)))
    s += case(f"SELECT {RELEASE};\n"
              + check("the purge never expires a released block", "knowledge.purge_quarantine(now() + interval '60 days') = 0 AND "
                      + status('false_positive') + " AND " + views(3)))
    s += case("UPDATE knowledge.quarantine_blocks SET quarantined_at = now() - interval '31 days';\n"
              + check("day 31 before the purge ran: a reviewer can still release", f"{RELEASE} = 2"))
    # 19 November 2026 is a Thursday: Friday and Saturday do not count, so it is overdue from Tuesday 24.
    s += case(
        "UPDATE knowledge.quarantine_blocks SET quarantined_at = '2026-11-19 12:00+02';\n"
        + check("not overdue on Monday", "(SELECT count(*) FROM knowledge.quarantine_overdue('2026-11-23 23:00+02')) = 0")
        + check("overdue on Tuesday", "(SELECT count(*) FROM knowledge.quarantine_overdue('2026-11-24 01:00+02')) = 1")
        + f"SELECT {CONFIRM};\n"
        + check("a reviewed one is never overdue", "(SELECT count(*) FROM knowledge.quarantine_overdue('2026-12-24 12:00+02')) = 0"))
    s += "DELETE FROM knowledge.documents;\n"
    s += check("evidence survives deleting the documents", count("chunk_quarantine", 2))
    s += check("PUBLIC cannot execute the four functions",
               "(SELECT count(*) FROM pg_proc p WHERE p.proname IN ('quarantine_content','confirm_quarantined',"
               "'release_quarantined','purge_quarantine') AND p.proacl IS NOT NULL AND NOT EXISTS "
               "(SELECT 1 FROM aclexplode(p.proacl) a WHERE a.grantee = 0)) = 4")
    s += "ROLLBACK;\n"
    return s


def test_the_checks_of_the_quarantine_proposal(scratch_db_url):
    notices = []
    with psycopg.connect(scratch_db_url, autocommit=True) as conn:
        conn.add_notice_handler(lambda diagnostic: notices.append(diagnostic.message_primary))
        conn.execute(build_script(ROLES_SQL + proposed_sql()))   # a failed check raises and names itself; the role is rolled back too
        assert conn.execute("SELECT to_regclass('knowledge.quarantine_blocks') IS NULL").fetchone()[0], "rolled back"
    passed = [n for n in notices if n.startswith("PASS")]
    assert len(passed) == CHECKS, passed
