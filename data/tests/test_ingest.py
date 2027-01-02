"""`python -m skillforge_data.ingest`: crawl a list and process every page. A fake fetcher and AI's fake functions (tests/fakes.py): no network.

The tests with the `db` fixture need PostgreSQL (they are skipped without it, and run in CI); the others need none.
"""
import json

import pytest
from fakes import (
    FakeEmbed,
    FakeExtract,
    FakeExtractConfig,
    fake_normalise_url,
    page_bytes,
)
from test_denylist_wiring import remove

from skillforge_data import ingest
from skillforge_data.crawler.fetcher import FetchResult
from skillforge_data.pipeline.process import ProcessResult
from skillforge_data.takedown import DENY_LIST_ENV

GUIDE = "https://docs.example.org/guide"
SECOND = "https://docs.example.org/second"
SPAM = "https://docs.example.org/spam"
ROBOTS = "https://docs.example.org/private"
DOWN = "https://docs.example.org/down"
REMOVED = "https://docs.example.org/removed"

PAGES = {
    GUIDE: page_bytes(("alpha one", "alpha two", "alpha three"), title="Guide"),
    SECOND: page_bytes(("bravo one", "bravo two"), title="Second"),
    SPAM: page_bytes((), title="Spam", reject=("too_short", "injection")),
    REMOVED: page_bytes(("removed text",), title="Removed"),
}


class FakeWeb:
    """A fetcher with no network: a page of PAGES, or `blocked` (robots), or `failed` (an error)."""

    def __init__(self):
        self.asked: list[str] = []

    def fetch(self, url, validators=None):
        self.asked.append(url)
        if url == ROBOTS:
            return FetchResult(url, "blocked", error="robots.txt forbids it", cause="robots_disallowed")
        if url == DOWN:
            return FetchResult(url, "failed", error="connection refused")
        return FetchResult(url, "ok", final_url=url, http_status=200, content=PAGES[url], content_type="application/json")


def urls_file(tmp_path, *urls):
    path = tmp_path / "urls.txt"
    path.write_text("\n".join(urls) + "\n", encoding="utf-8")
    return str(path)


def args(tmp_path, *urls, extra=()):
    return ["--urls", urls_file(tmp_path, *urls), "--domain", "technology/ai", "--domain", "legal/contracts", "--pipeline-version", "p1", *extra]


def ingest_main(argv, *, conn, web=None):
    return ingest.main(argv, conn=conn, fetcher=web or FakeWeb(), normalise_url=fake_normalise_url,
                       extract=FakeExtract(), embed=FakeEmbed(), extract_config=FakeExtractConfig())


def report_of(capsys):
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


# ---------------------------------------------------------------------------------------- with PostgreSQL
def test_the_counts_are_right_for_processed_rejected_blocked_and_failed_pages(db, tmp_path, capsys):
    web = FakeWeb()
    assert ingest_main(args(tmp_path, GUIDE, SECOND, SPAM, ROBOTS, DOWN), conn=db, web=web) == 0
    report = report_of(capsys)
    assert report["status"] == "partial"
    assert (report["pages_fetched"], report["pages_processed"], report["pages_rejected"]) == (3, 2, 1)
    assert (report["pages_blocked"], report["pages_failed"], report["pages_unchanged"]) == (1, 1, 0)
    assert report["rejected_reasons"] == {"injection": 1, "too_short": 1}
    assert (report["documents"], report["chunks"], report["embeddings"]) == (3, 5, 5), "3 + 2 chunks; the rejected page has none"
    assert report["per_domain"] == {"technology/ai": {"documents": 3, "chunks": 5, "embeddings": 5},
                                    "legal/contracts": {"documents": 3, "chunks": 5, "embeddings": 5}}
    assert "connection refused" in report["errors"][0]


def test_a_rejected_page_stores_no_chunk_and_no_embedding(db, tmp_path, capsys):
    assert ingest_main(args(tmp_path, SPAM), conn=db) == 0
    report = report_of(capsys)
    assert (report["pages_rejected"], report["chunks"], report["embeddings"]) == (1, 0, 0)
    assert db.execute("SELECT count(*) FROM knowledge.chunks").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM knowledge.embeddings").fetchone()[0] == 0
    assert db.execute("SELECT quality_ok, quality_reasons FROM knowledge.documents").fetchall() == [(False, ["too_short", "injection"])]


def test_the_pages_are_stored_in_the_active_config_and_the_views_show_them(db, tmp_path, capsys):
    assert ingest_main(args(tmp_path, GUIDE, SECOND), conn=db) == 0
    assert db.execute("SELECT count(*) FROM knowledge.knowledge_chunks").fetchone()[0] == 5
    assert db.execute("SELECT count(*) FROM knowledge.active_config").fetchone()[0] == 1


def test_a_second_run_on_the_same_pages_is_unchanged_and_adds_nothing(db, tmp_path, capsys):
    assert ingest_main(args(tmp_path, GUIDE, SECOND), conn=db) == 0
    capsys.readouterr()
    assert ingest_main(args(tmp_path, GUIDE, SECOND), conn=db) == 0
    report = report_of(capsys)
    assert report["pages_unchanged"] >= 2 and report["pages_processed"] == 0
    assert db.execute("SELECT count(*) FROM knowledge.chunks").fetchone()[0] == 5


def test_a_url_on_the_deny_list_is_not_fetched_and_has_no_chunks(db, tmp_path, empty_deny_list, capsys):
    remove(empty_deny_list, REMOVED)
    web = FakeWeb()
    assert ingest_main(args(tmp_path, GUIDE, REMOVED), conn=db, web=web) == 0
    report = report_of(capsys)
    assert REMOVED not in web.asked, "a removed URL is never requested"
    assert (report["pages_blocked"], report["pages_fetched"], report["documents"], report["chunks"]) == (1, 1, 1, 3)
    assert db.execute("SELECT count(*) FROM knowledge.sources WHERE url = %s", (REMOVED,)).fetchone()[0] == 0


def test_the_command_refuses_a_database_that_serves_another_chunk_config(db, tmp_path, capsys):
    db.execute("INSERT INTO knowledge.active_config (chunk_config_hash, embedding_version) VALUES (%s, 'another')", ("0" * 64,))
    web = FakeWeb()
    assert ingest_main(args(tmp_path, GUIDE), conn=db, web=web) == 2
    assert web.asked == [], "nothing is fetched when the new rows would never be seen"


def test_the_limit_takes_the_first_pages_of_the_file_only(db, tmp_path, capsys):
    web = FakeWeb()
    assert ingest_main(args(tmp_path, GUIDE, SECOND, SPAM, extra=["--limit", "2"]), conn=db, web=web) == 0
    report = report_of(capsys)
    assert web.asked == [GUIDE, SECOND] and report["urls_given"] == 2 and report["limit"] == 2


# ---------------------------------------------------------------------------------------- without a database
class NoRows:
    """A connection that knows nothing: no active config. The one row the crawler asks for (the licence of a source) is `unknown`."""

    def execute(self, sql, *a, **kw):
        self.sql = sql
        return self

    def fetchone(self):
        return ("unknown", "unknown") if "license" in self.sql else None

    def fetchall(self):
        return []


def test_without_the_deny_list_the_command_stops_and_fetches_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv(DENY_LIST_ENV, raising=False)
    web = FakeWeb()
    assert ingest_main(args(tmp_path, GUIDE), conn=NoRows(), web=web) == 1
    assert web.asked == []
    assert capsys.readouterr().out == "", "no report is printed for a run that did not happen"


def test_with_a_deny_list_that_cannot_be_read_the_command_stops_and_fetches_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv(DENY_LIST_ENV, str(tmp_path / "does-not-exist.txt"))
    web = FakeWeb()
    assert ingest_main(args(tmp_path, GUIDE), conn=NoRows(), web=web) == 1
    assert web.asked == []


def test_the_limit_must_be_1_or_more(tmp_path):
    with pytest.raises(SystemExit):
        ingest_main(args(tmp_path, GUIDE, extra=["--limit", "0"]), conn=NoRows())


def test_every_page_handed_to_the_pipeline_gets_the_domains_of_the_command(tmp_path, monkeypatch, writes_stub):
    seen = []

    def fake_process(conn, page, **kw):
        seen.append((page.url, tuple(page.domains), kw["config"].pipeline_version))
        return ProcessResult(status="unchanged")

    monkeypatch.setattr(ingest, "process_document", fake_process)
    monkeypatch.setattr(ingest, "_counts", lambda *a, **k: {"documents": 0, "chunks": 0, "embeddings": 0, "per_domain": {}})
    assert ingest_main(args(tmp_path, GUIDE, SECOND), conn=NoRows()) == 0
    assert seen == [(GUIDE, ("technology/ai", "legal/contracts"), "p1"), (SECOND, ("technology/ai", "legal/contracts"), "p1")]


@pytest.fixture
def writes_stub(monkeypatch):
    """The crawler's own writes replaced (as in test_crawl_cli.py): only what is handed to the pipeline is the point here."""
    monkeypatch.setattr("skillforge_data.crawler.run.start_crawl_run", lambda *a, **kw: "run-1")
    monkeypatch.setattr("skillforge_data.crawler.run.bump_crawl_run", lambda *a, **kw: None)
    monkeypatch.setattr("skillforge_data.crawler.run.finish_crawl_run", lambda *a, **kw: None)
    monkeypatch.setattr("skillforge_data.crawler.run.upsert_source", lambda *a, **kw: "source-1")
