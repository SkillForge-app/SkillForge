"""DE-13: the list of URLs that `remove-url` writes reaches the crawler and the re-fetch job by itself (no `denied=`, no `url_denied=`)."""
from datetime import UTC, datetime

import httpx
import pytest
from fakes import fake_normalise_url, page_bytes
from test_pipeline import Env

from skillforge_data import takedown
from skillforge_data.crawler import Crawler, FetchConfig, HttpFetcher
from skillforge_data.refetch import Page, PageState, RefetchState, run_refetch
from skillforge_data.takedown import DENY_LIST_ENV, DenyListError, UrlDenyList

REMOVED = "https://people.example.org/staff/jane-doe"
SPELLED = "HTTPS://People.EXAMPLE.org/staff/jane-doe/#bio"       # the same page for today's normalisation
START = "https://start.example.org/go"
OK = "https://other.example.org/page"
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
CONFIG = FetchConfig(min_interval=0.0, retries=0)


class Web:
    """A fetcher over a fake transport. START redirects to REMOVED. `seen` is every URL that was requested."""

    def __init__(self, config=CONFIG, on_request=None):
        self.seen: list[str] = []

        def handler(request):
            self.seen.append(str(request.url))
            if on_request:
                on_request(str(request.url))
            if request.url.path == "/robots.txt":
                return httpx.Response(404)
            if str(request.url) == START:
                return httpx.Response(302, headers={"Location": REMOVED})
            return httpx.Response(200, text="<p>x</p>", headers={"Content-Type": "text/html"})

        client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
        self.fetcher = HttpFetcher(config, client=client, sleep=lambda s: None)

    def pages(self):
        return [url for url in self.seen if not url.endswith("/robots.txt")]


def remove(path, url=REMOVED):
    UrlDenyList(path, fake_normalise_url, create=True).add(url)


def crawl(conn, web, urls, config=CONFIG):
    return Crawler(conn, web.fetcher, fake_normalise_url, config=config, pipeline_version="p1").run(urls, domains=["technology/ai"])


def stale_state(*urls):
    """A re-fetch state written before a page was removed: it still holds it."""
    return RefetchState(True, [PageState(Page(url, httpx.URL(url).host, "0" * 64, "unknown", "unknown", "visible", f"d{n}", f"s{n}",
                                              ("technology/ai",))) for n, url in enumerate(urls)])


def refetch(conn, fetcher, state, **kw):
    kw.setdefault("config", CONFIG)
    return run_refetch(conn, None, fetcher, now=NOW, state=state, pipeline_version="p1", normalise_url=fake_normalise_url, **kw)


class Asked:
    """A fetcher that is not HttpFetcher and knows nothing about the list."""

    def __init__(self):
        self.asked: list[str] = []

    def fetch(self, url, validators=None):
        self.asked.append(url)
        raise RuntimeError("not needed")


# ------------------------------------------------------------------------------------------- without a database
@pytest.fixture
def no_database(monkeypatch):
    """The crawler's writes, replaced: what is asked of the network can be checked without PostgreSQL."""
    counted = []
    monkeypatch.setattr("skillforge_data.crawler.run.start_crawl_run", lambda *a, **kw: "run-1")
    monkeypatch.setattr("skillforge_data.crawler.run.bump_crawl_run", lambda conn, run, counter, error=None: counted.append(counter))
    monkeypatch.setattr("skillforge_data.crawler.run.finish_crawl_run", lambda *a, **kw: None)
    monkeypatch.setattr("skillforge_data.crawler.run.upsert_source", lambda *a, **kw: "source-1")
    return counted


@pytest.mark.parametrize("url", [REMOVED, SPELLED], ids=["as removed", "capital letters in scheme and host"])
def test_the_crawler_reads_the_list_by_itself(empty_deny_list, no_database, url):
    remove(empty_deny_list)
    web = Web()
    summary = crawl(None, web, [url])
    assert web.seen == [] and summary.blocked == 1 and no_database == ["pages_blocked"]


def test_a_redirect_to_a_removed_url_is_not_followed_by_the_crawler(empty_deny_list, no_database):
    remove(empty_deny_list)
    web = Web()
    assert crawl(None, web, [START]).blocked == 1
    assert web.pages() == [START]


def test_the_file_of_the_config_is_used_before_the_environment(tmp_path, monkeypatch, no_database):
    monkeypatch.delenv(DENY_LIST_ENV)
    remove(tmp_path / "mine.txt")
    web = Web()
    assert crawl(None, web, [REMOVED], config=FetchConfig(min_interval=0.0, deny_list_file=str(tmp_path / "mine.txt"))).blocked == 1
    assert web.seen == []


def break_the_list(how, path, tmp_path, monkeypatch):
    if how == "not configured":
        monkeypatch.delenv(DENY_LIST_ENV)
    elif how == "no such file":
        monkeypatch.setenv(DENY_LIST_ENV, str(tmp_path / "absent.txt"))
    elif how == "a folder":
        monkeypatch.setenv(DENY_LIST_ENV, str(tmp_path))
    elif how == "a line that is not a hash":
        path.write_text(REMOVED + "\n", encoding="utf-8")
    else:
        path.write_bytes(b"\xff\xfe\x00")


BROKEN = ["not configured", "no such file", "a folder", "a line that is not a hash", "not text"]


@pytest.mark.parametrize("how", BROKEN)
def test_a_crawl_stops_before_anything_when_the_list_cannot_be_read(how, empty_deny_list, tmp_path, monkeypatch):
    break_the_list(how, empty_deny_list, tmp_path, monkeypatch)
    web = Web()
    with pytest.raises(DenyListError) as stopped:
        crawl(None, web, [OK])                              # no connection at all: nothing may touch the database either
    assert web.seen == [] and "jane" not in str(stopped.value)


@pytest.mark.parametrize("how", BROKEN)
def test_a_re_fetch_stops_before_anything_when_the_list_cannot_be_read(how, empty_deny_list, tmp_path, monkeypatch):
    break_the_list(how, empty_deny_list, tmp_path, monkeypatch)
    web = Web()
    with pytest.raises(DenyListError):
        refetch(None, web.fetcher, stale_state(OK))
    assert web.seen == []


@pytest.mark.parametrize("url", [REMOVED, START], ids=["asked directly", "reached by a redirect"])
def test_the_re_fetch_job_reads_the_list_by_itself(empty_deny_list, url):
    remove(empty_deny_list)
    web = Web()
    state, report = refetch(None, web.fetcher, stale_state(url))
    assert web.pages() == ([START] if url == START else [])
    assert [p.reason for p in report.undecided] == ["the URL is on the deny-list"]
    assert "jane" not in state.to_json()


def test_the_re_fetch_job_does_not_give_a_removed_url_to_another_fetcher(empty_deny_list):
    remove(empty_deny_list)
    fetcher = Asked()
    refetch(None, fetcher, stale_state(REMOVED))
    assert fetcher.asked == []


def test_the_list_is_read_once_at_the_start_of_a_run(empty_deny_list, no_database):
    web = Web(on_request=lambda url: remove(empty_deny_list, OK) if url == "https://first.example.org/p" else None)
    crawl(None, web, ["https://first.example.org/p", OK])
    assert OK in web.pages(), "a URL removed during a run is not seen by that run"
    web.seen.clear()
    assert crawl(None, web, [OK]).blocked == 1 and web.seen == []


# ------------------------------------------------------------------------------------------------ on PostgreSQL
@pytest.fixture
def env(db):
    return Env(db)


def remove_by_command(db, tmp_path):
    """`remove-url` as it is run: no --deny-list, so the file of SKILLFORGE_DENY_LIST is written."""
    code = takedown.main([REMOVED, "--audit", str(tmp_path / "audit.jsonl"), "--apply"], conn=db, normalise_url=fake_normalise_url)
    assert code == 0


def counts(env):
    return env.db.execute("SELECT (SELECT count(*) FROM knowledge.sources), (SELECT count(*) FROM knowledge.documents), "
                          "(SELECT count(*) FROM knowledge.chunks)").fetchone()


def test_a_page_removed_by_remove_url_is_not_fetched_and_does_not_come_back(env, tmp_path):
    env.run(page_bytes(("jane doe leads the team",), title="Jane Doe"), url=REMOVED)
    remove_by_command(env.db, tmp_path)
    web = Web()
    summary = crawl(env.db, web, [SPELLED, START])
    assert web.pages() == [START] and summary.blocked == 2
    assert env.db.execute("SELECT url FROM knowledge.sources").fetchall() == [(START,)], "no row names the removed page"
    assert counts(env)[1:] == (0, 0)
    assert env.one("SELECT pages_blocked FROM knowledge.crawl_runs") == 2
    assert "jane" not in str(env.db.execute("SELECT * FROM knowledge.crawl_runs").fetchall())


def test_no_page_of_a_denied_host_is_fetched_however_the_host_is_written(env):
    config = FetchConfig(min_interval=0.0, retries=0, denylist=frozenset({"People.Example.ORG"}))
    web = Web(config=config)
    summary = crawl(env.db, web, [REMOVED, "https://PEOPLE.example.org/other"], config=config)
    assert web.seen == [] and summary.blocked == 2
    assert counts(env)[1:] == (0, 0)


def test_the_re_fetch_job_leaves_a_removed_page_alone(env, tmp_path):
    env.run(page_bytes(("jane doe leads the team",), title="Jane Doe"), url=REMOVED)
    remove_by_command(env.db, tmp_path)
    web = Web()
    state = stale_state(REMOVED)
    state.dry_run = False
    _, report = run_refetch(env.db, env.storage, web.fetcher, now=NOW, state=state, dry_run=False, config=CONFIG, pipeline_version="p1",
                            on_changed=lambda page: None, normalise_url=fake_normalise_url)
    assert web.seen == [] and len(report.undecided) == 1
    assert counts(env) == (0, 0, 0)
    assert env.db.execute("SELECT pages_blocked, error FROM knowledge.crawl_runs").fetchall() == [
        (1, "(removed URL): the URL is on the deny-list")]


def test_a_run_that_cannot_read_the_list_writes_nothing(env, empty_deny_list):
    empty_deny_list.write_text("not a hash\n", encoding="utf-8")
    with pytest.raises(DenyListError):
        crawl(env.db, Web(), [OK])
    assert env.one("SELECT count(*) FROM knowledge.crawl_runs") == 0 and counts(env) == (0, 0, 0)
