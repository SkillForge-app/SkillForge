"""DE-13: "remove this URL" (question 9 of docs/proposals/de-13-user-data.md).

The first group needs no database. The second uses the throwaway Postgres of conftest.py.
"""
import hashlib
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fakes import fake_normalise_url, page_bytes
from test_pipeline import Env

from skillforge_data.crawler import Crawler, FetchConfig, FetchResult, HttpFetcher
from skillforge_data.storage import BUCKET_CLEAN, BUCKET_RAW
from skillforge_data.storage.jobs import sweep_orphans
from skillforge_data.takedown import (
    CopiesWouldSurface,
    UrlDenyList,
    main,
    remove_url,
    url_sha256,
)

# A URL that names a person: nothing of it may end up in the deny-list file, the audit file or a log.
URL = "https://People.Example.org/staff/jane-doe/#bio"
CANONICAL = "https://people.example.org/staff/jane-doe"
OTHER = "https://mirror.example.net/staff/jane-doe"
KEY = hashlib.sha256(CANONICAL.encode()).hexdigest()
PAGE = page_bytes(("jane doe leads the team", "jane doe lives somewhere"), title="Jane Doe")


def deny_list(tmp_path, **kw):
    return UrlDenyList(tmp_path / "deny.txt", fake_normalise_url, **kw)


# --------------------------------------------------------------------------------------- no database needed
def test_the_deny_list_stores_a_hash_and_matches_any_spelling(tmp_path):
    denied = deny_list(tmp_path, create=True)
    assert URL not in denied

    denied.add(URL)

    assert URL in denied and CANONICAL in denied and CANONICAL + "?utm_source=x" in denied
    assert OTHER not in denied and "not a url" not in denied
    assert (tmp_path / "deny.txt").read_text(encoding="utf-8") == KEY + "\n"
    assert url_sha256(URL, fake_normalise_url) == KEY


def test_adding_twice_keeps_one_line(tmp_path):
    denied = deny_list(tmp_path, create=True)
    denied.add(URL)
    denied.add(CANONICAL)
    assert (tmp_path / "deny.txt").read_text(encoding="utf-8").count("\n") == 1


def test_a_missing_file_is_an_error_not_an_empty_list(tmp_path):
    with pytest.raises(FileNotFoundError):
        deny_list(tmp_path)


def test_a_line_that_is_not_a_hash_is_an_error(tmp_path):
    (tmp_path / "deny.txt").write_text(CANONICAL + "\n", encoding="utf-8")    # someone pasted the URL
    with pytest.raises(ValueError) as exc:
        CANONICAL in deny_list(tmp_path)  # noqa: B015 - the check itself raises
    assert "jane" not in str(exc.value)


def _fetcher(handler, denied):
    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    return HttpFetcher(FetchConfig(min_interval=0), client=client, sleep=lambda s: None, url_denied=denied.__contains__)


def test_the_fetcher_makes_no_request_for_a_denied_url(tmp_path):
    denied = deny_list(tmp_path, create=True)
    denied.add(URL)
    seen = []

    result = _fetcher(lambda request: seen.append(str(request.url)) or httpx.Response(200), denied).fetch(URL)

    assert result.outcome == "blocked" and seen == []
    assert "jane" not in result.error


def test_a_redirect_to_a_denied_url_is_not_followed(tmp_path):
    denied = deny_list(tmp_path, create=True)
    denied.add(URL)
    seen = []

    def handler(request):
        seen.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"Location": CANONICAL})

    result = _fetcher(handler, denied).fetch("https://short.example.com/j")

    assert result.outcome == "blocked" and seen == ["/robots.txt", "/j"]
    assert "jane" not in result.error


# ------------------------------------------------------------------------------------------ with the database
@pytest.fixture
def env(db):
    return Env(db)


def counts(env):
    return env.db.execute(
        "SELECT (SELECT count(*) FROM knowledge.sources), (SELECT count(*) FROM knowledge.documents), "
        "(SELECT count(*) FROM knowledge.chunks), (SELECT count(*) FROM knowledge.embeddings), "
        "(SELECT count(*) FROM knowledge.source_domains)"
    ).fetchone()


def remove(env, tmp_path, url=URL, **kw):
    return remove_url(env.db, url, normalise_url=fake_normalise_url, deny_list_path=tmp_path / "deny.txt",
                      audit_path=tmp_path / "audit.jsonl", **kw)


def test_dry_run_is_the_default_and_writes_nothing(env, tmp_path):
    env.run(PAGE, url=URL)
    before = counts(env)

    report = remove(env, tmp_path)

    assert report.applied is False and report.found is True
    assert (report.documents, report.chunks, report.embeddings, report.raw_objects, report.clean_objects) == (1, 2, 2, 1, 1)
    assert counts(env) == before
    assert list(tmp_path.iterdir()) == []


def test_apply_removes_the_source_and_leaves_the_objects_to_the_sweep(env, tmp_path):
    env.run(PAGE, url=URL)
    env.run(page_bytes(("another page",), title="Other"), url="https://people.example.org/other")

    report = remove(env, tmp_path, apply=True)

    assert report.applied is True
    assert counts(env) == (1, 1, 1, 1, 1)
    assert env.one("SELECT url FROM knowledge.sources") == "https://people.example.org/other"
    assert len(list(env.storage.list(BUCKET_RAW))) == 2, "the command itself deletes no object"
    sweep_orphans(env.db, env.storage, now=datetime.now(UTC) + timedelta(days=2))
    assert len(list(env.storage.list(BUCKET_RAW))) == 1 and len(list(env.storage.list(BUCKET_CLEAN))) == 1
    assert URL in deny_list(tmp_path)


def test_the_audit_line_and_the_log_hold_no_part_of_the_url(env, tmp_path, caplog):
    env.run(PAGE, url=URL)
    caplog.clear()

    with caplog.at_level("INFO", logger="skillforge_data.takedown"):
        remove(env, tmp_path, apply=True, now=datetime(2026, 12, 1, 12, tzinfo=UTC))

    text = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert json.loads(text) == {
        "at": "2026-12-01T12:00:00+00:00", "action": "remove_url", "url_sha256": KEY, "found": True, "documents": 1,
        "chunks": 2, "embeddings": 2, "raw_objects": 1, "clean_objects": 1, "raw_shared": 0, "visible_copies": 0,
    }
    logged = "\n".join(r.getMessage() for r in caplog.records if r.name == "skillforge_data.takedown")
    assert logged and "jane" not in logged and "example" not in logged
    assert "jane" not in text and "jane" not in (tmp_path / "deny.txt").read_text(encoding="utf-8")


def test_a_url_that_was_never_stored_is_still_denied_and_said_so(env, tmp_path):
    report = remove(env, tmp_path, apply=True)

    assert report.found is False and report.documents == 0
    assert URL in deny_list(tmp_path)
    assert json.loads((tmp_path / "audit.jsonl").read_text(encoding="utf-8"))["found"] is False


def test_running_it_again_is_safe(env, tmp_path):
    env.run(PAGE, url=URL)
    remove(env, tmp_path, apply=True)

    report = remove(env, tmp_path, apply=True)

    assert report.found is False
    assert (tmp_path / "deny.txt").read_text(encoding="utf-8").count("\n") == 1


def _with_a_copy(env):
    original = env.run(PAGE, url=URL)
    copy = env.run(PAGE, url=OTHER)
    env.db.execute("UPDATE knowledge.documents SET duplicate_of = %s WHERE id = %s",
                   (original.document_id, copy.document_id))


def test_it_refuses_when_a_hidden_copy_would_appear_in_search(env, tmp_path):
    _with_a_copy(env)
    before = counts(env)
    assert remove(env, tmp_path).visible_copies == [OTHER]            # the dry run names them

    with pytest.raises(CopiesWouldSurface) as exc:
        remove(env, tmp_path, apply=True)

    assert exc.value.report.visible_copies == [OTHER] and "jane" not in str(exc.value)
    assert counts(env) == before and list(tmp_path.iterdir()) == []


def test_with_accept_copies_the_copy_becomes_the_visible_one(env, tmp_path):
    _with_a_copy(env)

    report = remove(env, tmp_path, apply=True, accept_copies=True)

    assert report.visible_copies == [OTHER]
    assert env.db.execute("SELECT DISTINCT source_url FROM knowledge.knowledge_chunks").fetchall() == [(OTHER,)]
    assert env.one("SELECT count(*) FROM knowledge.documents WHERE duplicate_of IS NOT NULL") == 0


def test_removing_the_copy_first_needs_no_flag(env, tmp_path):
    _with_a_copy(env)

    remove(env, tmp_path, url=OTHER, apply=True)
    report = remove(env, tmp_path, apply=True)

    assert report.visible_copies == [] and counts(env)[:2] == (0, 0)


def test_a_raw_object_that_another_source_uses_is_kept_and_counted(env, tmp_path):
    env.run(PAGE, url=URL)
    env.run(PAGE, url="https://people.example.org/staff/jane-doe-copy")      # same host, same bytes: one raw object

    report = remove(env, tmp_path, apply=True)

    assert (report.raw_objects, report.raw_shared) == (0, 1)
    sweep_orphans(env.db, env.storage, now=datetime.now(UTC) + timedelta(days=2))
    assert len(list(env.storage.list(BUCKET_RAW))) == 1


class RecordingFetcher:
    def __init__(self):
        self.asked = []

    def fetch(self, url, validators=None):
        self.asked.append(url)
        return FetchResult(url=url, outcome="ok", final_url=url, http_status=200, content=PAGE, content_type="text/html")


def test_the_crawler_does_not_fetch_or_store_a_denied_url_again(env, tmp_path):
    env.run(PAGE, url=URL)
    remove(env, tmp_path, apply=True)
    fetcher = RecordingFetcher()
    crawler = Crawler(env.db, fetcher, fake_normalise_url, config=FetchConfig(), pipeline_version="test",
                      denied=deny_list(tmp_path))

    summary = crawler.run([URL], domains=["technology/ai"])

    assert fetcher.asked == []
    assert (summary.blocked, summary.fetched, summary.failed, summary.status) == (1, 0, 0, "succeeded")
    assert env.one("SELECT count(*) FROM knowledge.sources") == 0, "the URL must not come back as a source row"
    assert env.one("SELECT error FROM knowledge.crawl_runs") is None


def test_the_command_is_a_dry_run_unless_apply_is_given(env, tmp_path, capsys):
    env.run(PAGE, url=URL)
    args = [URL, "--deny-list", str(tmp_path / "deny.txt"), "--audit", str(tmp_path / "audit.jsonl")]

    assert main(args, conn=env.db, normalise_url=fake_normalise_url) == 0
    assert "dry run" in capsys.readouterr().out and counts(env)[0] == 1

    assert main([*args, "--apply"], conn=env.db, normalise_url=fake_normalise_url) == 0
    assert counts(env)[0] == 0


def test_the_command_exits_2_when_copies_would_appear(env, tmp_path, capsys):
    _with_a_copy(env)
    args = [URL, "--deny-list", str(tmp_path / "deny.txt"), "--audit", str(tmp_path / "audit.jsonl"), "--apply"]

    assert main(args, conn=env.db, normalise_url=fake_normalise_url) == 2

    assert OTHER in capsys.readouterr().out and counts(env)[0] == 2
