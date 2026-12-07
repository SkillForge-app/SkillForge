"""DE-04: a fetch result says why it ended, in fields and not only in the error text.

A re-fetch job has to tell "robots.txt forbids the page" from "robots.txt cannot be reached", and a timeout from a redirect loop.
No network: every request goes to an httpx.MockTransport (the last test also needs the database).
"""
from datetime import UTC, datetime

import httpx
import pytest
from fakes import fake_normalise_url

from skillforge_data.cache import due_for_recrawl
from skillforge_data.crawler import Crawler, FetchConfig, HttpFetcher
from skillforge_data.freshness import FreshnessRules

PAGE = httpx.Response(200, text="<p>x</p>", headers={"Content-Type": "text/html"})


def _page():
    return httpx.Response(200, text="<p>x</p>", headers={"Content-Type": "text/html"})


def _fetcher(routes, **config):
    """`routes` maps "host/path" to a Response factory or an exception class. A robots.txt that is not listed is a 404 (no rules)."""

    def handler(request: httpx.Request) -> httpx.Response:
        key = f"{request.url.host}{request.url.path}"
        route = routes.get(key)
        if route is None:
            return httpx.Response(404) if request.url.path == "/robots.txt" else _page()
        if isinstance(route, type) and issubclass(route, Exception):
            raise route("boom", request=request)
        return route()

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    return HttpFetcher(FetchConfig(min_interval=0.0, **{"retries": 0, **config}), client=client, sleep=lambda s: None)


def _robots(text="", status=200):
    return lambda: httpx.Response(status, text=text)


def _to(location, status=301):
    return lambda: httpx.Response(status, headers={"Location": location})


URL = "https://a.example/p"
FORBID = "User-agent: *\nDisallow: /p\n"


# ---------------------------------------------------------------- (a) forbidden is not the same as unreachable
def test_a_robots_rule_that_forbids_the_page():
    result = _fetcher({"a.example/robots.txt": _robots(FORBID)}).fetch(URL)
    assert (result.outcome, result.cause, result.robots_allowed) == ("blocked", "robots_disallowed", False)


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_robots_txt(status):
    result = _fetcher({"a.example/robots.txt": _robots(status=status)}).fetch(URL)
    assert (result.outcome, result.cause, result.cause_detail, result.robots_allowed) == ("blocked", "robots_refused", str(status), False)


@pytest.mark.parametrize(
    ("route", "detail"),
    [
        (_robots(status=503), "503"),
        (_robots(status=429), "429"),
        (httpx.ReadTimeout, "timeout"),
        (httpx.ConnectError, "network error"),
        (_to("https://a.example/robots.txt"), "redirect loop"),
        (lambda: httpx.Response(301), "bad redirect"),
        (_robots("#" * (513 * 1024)), "too large"),
    ],
)
def test_an_unreachable_robots_txt_is_not_a_forbidding_one(route, detail):
    result = _fetcher({"a.example/robots.txt": route}).fetch(URL)
    assert (result.outcome, result.cause, result.cause_detail) == ("blocked", "robots_unreachable", detail)
    assert result.robots_allowed is None and result.robots_checked_at is None, "we do not know the rules"
    assert f"({detail})" in result.error


def test_too_many_robots_redirects_and_a_redirect_to_a_denied_host_are_named():
    chain = {"a.example/robots.txt": _to("https://a.example/r1")}
    chain.update({f"a.example/r{i}": _to(f"https://a.example/r{i + 1}") for i in range(1, 8)})
    assert _fetcher(chain).fetch(URL).cause_detail == "too many redirects"
    denied = _fetcher({"a.example/robots.txt": _to("https://no.example/robots.txt")}, denylist=frozenset({"no.example"}))
    assert denied.fetch(URL).cause_detail == "redirect to a denied host"


# ------------------------------------------------------------------- (b) timeout, loop, and the other failures
@pytest.mark.parametrize(
    ("routes", "outcome", "cause", "status"),
    [
        ({"a.example/p": httpx.ReadTimeout}, "failed", "timeout", None),
        ({"a.example/p": httpx.ConnectError}, "failed", "network", None),
        ({"a.example/p": _to("/p")}, "failed", "redirect_loop", 301),
        ({"a.example/p": _to("/q"), "a.example/q": _to("/p")}, "failed", "redirect_loop", 301),
        ({"a.example/p": _to("/1"), **{f"a.example/{i}": _to(f"/{i + 1}") for i in range(1, 9)}}, "failed", "too_many_redirects", 301),
        ({"a.example/p": lambda: httpx.Response(301)}, "failed", "bad_redirect", 301),
        ({"a.example/p": _to("ftp://a.example/x")}, "failed", "bad_redirect", None),
        ({"a.example/p": lambda: httpx.Response(404)}, "failed", "http_status", 404),
        ({"a.example/p": lambda: httpx.Response(503)}, "failed", "http_status", 503),
        ({"a.example/p": lambda: httpx.Response(429, headers={"Retry-After": "999"})}, "failed", "http_status", 429),
    ],
)
def test_every_failure_has_its_own_cause(routes, outcome, cause, status):
    result = _fetcher(routes).fetch(URL)
    assert (result.outcome, result.cause, result.http_status) == (outcome, cause, status)


def test_a_body_over_the_limit_a_denied_host_and_a_bad_url_have_a_cause():
    assert _fetcher({}, max_bytes=2).fetch(URL).cause == "too_large"
    assert _fetcher({}, denylist=frozenset({"a.example"})).fetch(URL).cause == "denylist"
    assert _fetcher({}).fetch("ftp://a.example/x").cause == "bad_url"


def test_a_page_that_works_has_no_cause():
    result = _fetcher({}).fetch(URL)
    assert (result.outcome, result.cause, result.cause_detail, result.error) == ("ok", None, None, None)


# ------------------------------------------------------------- (c) robots_allowed is about the last hop asked
def test_a_redirect_to_a_forbidden_page_records_not_allowed():
    routes = {"a.example/start": _to("https://b.example/p"), "b.example/robots.txt": _robots(FORBID)}
    result = _fetcher(routes).fetch("https://a.example/start")
    assert (result.outcome, result.cause, result.robots_allowed) == ("blocked", "robots_disallowed", False)
    assert result.robots_checked_at is not None


def test_a_redirect_to_a_host_whose_robots_txt_is_unreachable_records_nothing():
    routes = {"a.example/start": _to("https://b.example/p"), "b.example/robots.txt": httpx.ReadTimeout}
    result = _fetcher(routes).fetch("https://a.example/start")
    assert (result.cause, result.robots_allowed, result.robots_checked_at) == ("robots_unreachable", None, None)


def test_a_redirect_to_a_denied_host_records_nothing():
    fetcher = _fetcher({"a.example/start": _to("https://no.example/p")}, denylist=frozenset({"no.example"}))
    result = fetcher.fetch("https://a.example/start")
    assert (result.cause, result.robots_allowed, result.robots_checked_at) == ("denylist", None, None)


@pytest.mark.parametrize("entry", ["no.example", "NO.EXAMPLE", "No.Example"], ids=["lower", "upper", "mixed"])
@pytest.mark.parametrize("url", ["https://no.example/p", "https://No.EXAMPLE/p"], ids=["lower url", "mixed url"])
def test_a_denied_host_is_denied_however_it_is_written(entry, url):
    denied = frozenset({entry})
    result = _fetcher({}, denylist=denied).fetch(url)
    assert (result.outcome, result.cause) == ("blocked", "denylist")
    redirected_robots = _fetcher({"a.example/robots.txt": _to("https://no.example/robots.txt")}, denylist=denied).fetch(URL)
    assert redirected_robots.cause_detail == "redirect to a denied host"


# ------------------------------------------------------------------ (d) nothing is inherited from an old step
@pytest.mark.parametrize(
    "second_hop",
    [{"b.example/p": httpx.ReadTimeout}, {"b.example/robots.txt": _robots(FORBID)}, {"b.example/robots.txt": _robots(status=503)}],
)
def test_the_status_of_an_earlier_hop_is_not_kept(second_hop):
    result = _fetcher({"a.example/start": _to("https://b.example/p"), **second_hop}).fetch("https://a.example/start")
    assert result.outcome in ("failed", "blocked") and result.http_status is None


def test_the_error_of_an_earlier_attempt_is_not_kept():
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("first try")
        return _page()

    result = _fetcher({"a.example/p": flaky}, retries=1).fetch(URL)
    assert (result.outcome, result.error, result.cause) == ("ok", None, None)


# ----------------------------------------------------------------------------------- what the database keeps
def test_an_unreachable_robots_txt_does_not_take_a_source_out_of_the_re_crawl_schedule(db):
    fetcher = _fetcher({"a.example/robots.txt": _robots(status=503), "b.example/robots.txt": _robots(FORBID)})
    crawler = Crawler(db, fetcher, fake_normalise_url, config=fetcher.config, pipeline_version="p1")
    summary = crawler.run([URL, "https://b.example/p"], domains=["technology/ai"])
    assert summary.blocked == 2, "neither page was requested"
    rows = dict(db.execute("SELECT host, robots_allowed FROM knowledge.sources").fetchall())
    assert rows == {"a.example": None, "b.example": False}
    due = due_for_recrawl(db, rules=FreshnessRules(), now=datetime.now(UTC))
    assert [source.host for source in due] == ["a.example"]


class _BreaksWhileReading(httpx.SyncByteStream):
    def __iter__(self):
        raise httpx.ReadTimeout("the body stopped coming")
        yield b""                                    # pragma: no cover - makes this a generator


def test_a_robots_txt_that_times_out_while_being_read_is_unreachable():
    result = _fetcher({"a.example/robots.txt": lambda: httpx.Response(200, stream=_BreaksWhileReading())}).fetch(URL)
    assert (result.outcome, result.cause, result.cause_detail) == ("blocked", "robots_unreachable", "timeout")
