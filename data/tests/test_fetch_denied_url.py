"""DE-04, DE-13: a URL on the deny-list of removed URLs, seen through the fields of the fetch result.

Where the removal (`url_denied`) and the fetch causes meet. No network: every request goes to an httpx.MockTransport.
"""
import httpx
import pytest

from skillforge_data.crawler import FetchConfig, HttpFetcher

START = "https://start.example/go"
REMOVED = "https://removed.example/staff/someone"


def _fetch(url, *, robots_status=404):
    """Fetch `url` with REMOVED on the deny-list; returns (result, every URL that was requested). START redirects to REMOVED."""
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(robots_status)
        if str(request.url) == START:
            return httpx.Response(302, headers={"Location": REMOVED})
        return httpx.Response(200, text="<p>x</p>", headers={"Content-Type": "text/html"})

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    fetcher = HttpFetcher(FetchConfig(min_interval=0.0, retries=0), client=client, sleep=lambda s: None,
                          url_denied={REMOVED}.__contains__)
    return fetcher.fetch(url), seen


def _fields(result):
    return result.outcome, result.cause, result.cause_detail, result.robots_allowed, result.robots_checked_at


DENIED = ("blocked", "denylist", "url", None, None)


@pytest.mark.parametrize("robots_status", [404, 403, 503])      # whatever robots.txt would say, it is never asked
def test_a_removed_url_asked_directly_has_the_denylist_cause_and_nothing_is_requested(robots_status):
    result, seen = _fetch(REMOVED, robots_status=robots_status)
    assert _fields(result) == DENIED
    assert seen == []
    assert "someone" not in result.error


def test_a_removed_url_reached_by_a_redirect_has_the_denylist_cause_and_is_not_requested():
    result, seen = _fetch(START)
    assert _fields(result) == DENIED, "the allowed answer of the earlier hop is not kept"
    assert seen == ["https://start.example/robots.txt", START], "nothing at all is asked of the removed URL's host"
    assert result.http_status is None
    assert "someone" not in result.error
