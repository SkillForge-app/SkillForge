"""DE-04: `python -m skillforge_data.crawler`, the command that runs one crawl (what compose.scraping.yaml's `crawler` service runs)."""
import json
import logging
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from fakes import fake_normalise_url
from test_denylist_wiring import OK, REMOVED, Web, remove

from skillforge_data.crawler import FetchConfig, HttpFetcher
from skillforge_data.crawler import cli as crawl_cli
from skillforge_data.takedown import DENY_LIST_ENV

OTHER = "https://other.example.org/second"
DATA = Path(__file__).resolve().parents[1]


def urls_file(tmp_path, *lines):
    path = tmp_path / "urls.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


def args(tmp_path, *lines, extra=()):
    return ["--urls", urls_file(tmp_path, *lines), "--domain", "technology/ai", "--pipeline-version", "p1", *extra]


def steps(caplog):
    """The JSON lines of the command: {step: line}."""
    lines = [json.loads(r.getMessage()) for r in caplog.records if r.name == "skillforge.data.crawl"]
    assert all(line["event"] == "crawl.step" for line in lines)
    return {line["step"]: line for line in lines}


@pytest.fixture
def writes(monkeypatch):
    """The crawler's writes, replaced (the same as for the tests of the deny-list): what is asked of the network is the point here."""
    seen = {"counters": [], "sources": [], "runs": []}
    monkeypatch.setattr("skillforge_data.crawler.run.start_crawl_run", lambda *a, **kw: seen["runs"].append(kw) or "run-1")
    monkeypatch.setattr("skillforge_data.crawler.run.bump_crawl_run", lambda conn, run, counter, error=None: seen["counters"].append(counter))
    monkeypatch.setattr("skillforge_data.crawler.run.finish_crawl_run", lambda *a, **kw: None)
    monkeypatch.setattr("skillforge_data.crawler.run.upsert_source", lambda *a, **kw: seen["sources"].append(kw) or "source-1")
    return seen


def web_of(status):
    """A fetcher whose every page answers `status`."""
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(status, text="<p>x</p>", headers={"Content-Type": "text/html"})

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    return HttpFetcher(FetchConfig(min_interval=0.0, retries=0), client=client, sleep=lambda s: None)


class FakeConnection:
    """What `Crawler` asks of the connection once the writes are replaced: the licence of the source row."""

    def execute(self, *args, **kw):
        return self

    def fetchone(self):
        return ("unknown", "unknown")


def run(argv, *, web=None, conn=None, normalise_url=fake_normalise_url):
    web = web or Web()
    conn = conn or FakeConnection()
    return crawl_cli.main(argv, conn=conn, fetcher=web.fetcher if hasattr(web, "fetcher") else web, normalise_url=normalise_url)


# -------------------------------------------------------------------------------------------------- it works
def test_a_crawl_that_works_exits_0_and_writes_one_json_line_per_step(tmp_path, writes, caplog):
    caplog.set_level(logging.INFO)
    web = Web()
    assert run(args(tmp_path, "# the first list", "", OK, f"{OTHER}\tcc-by-4.0"), web=web) == 0
    assert web.pages() == [OK, OTHER]
    done = steps(caplog)
    assert list(done) == ["read_urls", "normalise", "crawl"] and all(line["ok"] for line in done.values())
    assert done["read_urls"]["urls"] == 2
    assert done["crawl"]["status"] == "succeeded" and done["crawl"]["fetched"] == 2 and done["crawl"]["failed"] == 0
    assert writes["runs"][0]["pipeline_version"] == "p1"
    assert "CC-BY-4.0" in [source.get("license") for source in writes["sources"]], "the label of the list gives the licence"


def test_a_removed_url_in_the_list_is_blocked_and_the_run_still_succeeds(tmp_path, empty_deny_list, writes, caplog):
    caplog.set_level(logging.INFO)
    remove(empty_deny_list)
    web = Web()
    assert run(args(tmp_path, REMOVED, OK), web=web) == 0
    assert web.pages() == [OK] and steps(caplog)["crawl"]["blocked"] == 1
    assert "jane" not in caplog.text


def test_a_run_where_some_pages_fail_is_partial_and_exits_0(tmp_path, writes, caplog):
    caplog.set_level(logging.INFO)

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(404 if "second" in str(request.url) else 200, text="<p>x</p>", headers={"Content-Type": "text/html"})

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    web = HttpFetcher(FetchConfig(min_interval=0.0, retries=0), client=client, sleep=lambda s: None)
    assert run(args(tmp_path, OK, OTHER), web=web) == 0
    assert steps(caplog)["crawl"]["status"] == "partial"


def test_a_run_where_every_page_fails_exits_1(tmp_path, writes, caplog):
    caplog.set_level(logging.INFO)
    assert run(args(tmp_path, OK, OTHER), web=web_of(404)) == 1
    assert steps(caplog)["crawl"]["status"] == "failed" and not steps(caplog)["crawl"]["ok"]


# ------------------------------------------------------------------------------------------------ it stops
@pytest.mark.parametrize("how", ["not set", "no such file", "a line that is not a hash"])
def test_without_a_readable_deny_list_it_stops_before_anything_is_requested_or_written(tmp_path, empty_deny_list, monkeypatch, writes, caplog, how):
    caplog.set_level(logging.INFO)
    if how == "not set":
        monkeypatch.delenv(DENY_LIST_ENV)
    elif how == "no such file":
        monkeypatch.setenv(DENY_LIST_ENV, str(tmp_path / "absent.txt"))
    else:
        empty_deny_list.write_text("https://jane.example/doe\n", encoding="utf-8")
    web = Web()
    assert run(args(tmp_path, OK), web=web) == 1
    crawl = steps(caplog)["crawl"]
    assert not crawl["ok"] and "removed URLs" in crawl["error"] and "jane" not in caplog.text
    assert web.seen == [] and writes["runs"] == [] and writes["counters"] == []


def test_without_a_connection_it_stops(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    web = Web()
    assert crawl_cli.main(args(tmp_path, OK), fetcher=web.fetcher, normalise_url=fake_normalise_url) == 1
    assert "DATABASE_URL" in steps(caplog)["connect"]["error"] and web.seen == []


def test_a_database_that_cannot_be_reached_stops_it_and_the_text_does_not_quote_the_url(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:secret-word@127.0.0.1:1/skillforge")
    assert crawl_cli.main(args(tmp_path, OK), fetcher=Web().fetcher, normalise_url=fake_normalise_url) == 1
    assert "secret-word" not in caplog.text and not steps(caplog)["connect"]["ok"]


def test_without_a_way_to_compare_urls_it_stops_with_the_reason(tmp_path, monkeypatch, caplog):
    """The crawler's image has no AI package: its `normalise_url` is missing there."""
    caplog.set_level(logging.INFO)

    def missing():
        def normalise(url):
            raise ImportError("AI's code (the `skillforge` package, ai/core) is not installed")
        return normalise

    monkeypatch.setattr("skillforge_data.adapters.ai.make_normalise_url", missing)
    web = Web()
    assert crawl_cli.main(args(tmp_path, OK), conn=object(), fetcher=web.fetcher) == 1
    assert "not installed" in steps(caplog)["normalise"]["error"] and web.seen == []


def test_a_list_of_urls_that_cannot_be_read_stops_it(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    argv = ["--urls", str(tmp_path / "absent.txt"), "--domain", "technology/ai", "--pipeline-version", "p1"]
    assert run(argv) == 1
    assert not steps(caplog)["read_urls"]["ok"]


@pytest.mark.parametrize("missing", ["--urls", "--domain", "--pipeline-version"])
def test_what_the_crawl_needs_has_to_be_given(tmp_path, missing):
    given = {"--urls": urls_file(tmp_path, OK), "--domain": "technology/ai", "--pipeline-version": "p1"}
    del given[missing]
    with pytest.raises(SystemExit) as stopped:
        crawl_cli.main([part for pair in given.items() for part in pair])
    assert stopped.value.code == 2


def test_the_module_can_be_run_with_python_dash_m():
    done = subprocess.run([sys.executable, "-m", "skillforge_data.crawler", "--help"], cwd=DATA, check=False, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and "--urls" in done.stdout and "--pipeline-version" in done.stdout


# ------------------------------------------------------------------------------------------------ on PostgreSQL
def test_a_crawl_is_recorded_in_crawl_runs_and_a_removed_url_leaves_no_row(db, tmp_path, empty_deny_list):
    remove(empty_deny_list)
    web = Web()
    assert crawl_cli.main(args(tmp_path, REMOVED, OK), conn=db, fetcher=web.fetcher, normalise_url=fake_normalise_url) == 0
    assert web.pages() == [OK]
    assert db.execute("SELECT status, pipeline_version, pages_fetched, pages_blocked FROM knowledge.crawl_runs").fetchall() == [
        ("succeeded", "p1", 1, 1)]
    assert db.execute("SELECT url FROM knowledge.sources").fetchall() == [(OK,)]
