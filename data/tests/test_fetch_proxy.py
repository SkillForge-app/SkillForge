"""DE-04: a refusal by the egress proxy (OPS-09) is told apart from a network error: `cause = "proxy_denied"`.

The proxy of devops/scraping/proxy/egress_proxy.py answers a refusal with `403` and the header `X-SkillForge-Proxy: denied`, for a plain request
(an absolute `http://` URL) and for `CONNECT` (https). A name that does not resolve, or an upstream that does not answer, is a `502`. No network:
a small proxy on 127.0.0.1 gives the answers, and httpx is the real one.
"""
import socketserver
import threading

import httpx
import pytest

from skillforge_data.crawler import FetchConfig, HttpFetcher

BODY = b"blocked by the SkillForge scraping proxy\r\n"
DENIED = (b"HTTP/1.1 403 Forbidden\r\nContent-Type: text/plain\r\nConnection: close\r\nX-SkillForge-Proxy: denied\r\n"
          b"Content-Length: " + str(len(BODY)).encode() + b"\r\n\r\n" + BODY)
BAD_GATEWAY = b"HTTP/1.1 502 Bad Gateway\r\nContent-Type: text/plain\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
ORIGIN_403 = b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"           # a site's own 403: no proxy header
EMPTY_ROBOTS = b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
CONFIG = FetchConfig(min_interval=0.0, retries=2, backoff_base=0.0)


class FakeProxy:
    """`answer(first_line)` returns the bytes to send back, or None to close the connection without a word. `lines` is what it was asked."""

    def __init__(self, answer):
        self.lines: list[str] = []
        owner = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                data = b""
                while b"\r\n\r\n" not in data:
                    chunk = self.request.recv(4096)
                    if not chunk:
                        return
                    data += chunk
                line = data.split(b"\r\n", 1)[0].decode("latin-1")
                owner.lines.append(line)
                reply = answer(line)
                if reply is not None:
                    self.request.sendall(reply)

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def proxy():
    made = []

    def make(answer):
        made.append(FakeProxy(answer))
        return made[-1]

    yield make
    for item in made:
        item.close()


def fetcher_through(proxy_url, config=CONFIG):
    client = httpx.Client(proxy=proxy_url, timeout=5.0, follow_redirects=False)
    return HttpFetcher(config, client=client, sleep=lambda s: None)


def robots_ok_then(answer):
    """The proxy lets robots.txt through and gives `answer` for everything else."""
    return lambda line: EMPTY_ROBOTS if line.split(" ")[1].endswith("/robots.txt") else answer


# ------------------------------------------------------------------------------------------------------ plain HTTP
def test_a_refusal_of_the_proxy_for_a_plain_page_is_proxy_denied(proxy):
    fake = proxy(robots_ok_then(DENIED))
    result = fetcher_through(fake.url).fetch("http://site.example/page")
    assert (result.outcome, result.cause, result.cause_detail, result.http_status) == ("failed", "proxy_denied", "http", None)
    assert len([line for line in fake.lines if not line.split(" ")[1].endswith("/robots.txt")]) == 1, "a refusal is not tried again"


def test_a_403_of_the_site_itself_stays_a_403_of_the_page(proxy):
    result = fetcher_through(proxy(robots_ok_then(ORIGIN_403)).url).fetch("http://site.example/page")
    assert (result.cause, result.http_status) == ("http_status", 403)


def test_a_refusal_of_the_proxy_for_robots_txt_is_proxy_denied_and_no_page_is_asked_for(proxy):
    fake = proxy(lambda line: DENIED)
    result = fetcher_through(fake.url).fetch("http://site.example/page")
    assert result.cause == "proxy_denied" and result.robots_allowed is None
    assert [line.split(" ")[1] for line in fake.lines] == ["http://site.example/robots.txt"]


def test_a_redirect_to_an_address_the_proxy_refuses_is_proxy_denied_at_that_hop(proxy):
    def answer(line):
        if line.split(" ")[1].endswith("/robots.txt"):
            return EMPTY_ROBOTS
        if "start.example" in line:
            return b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/admin\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
        return DENIED

    result = fetcher_through(proxy(answer).url).fetch("http://start.example/go")
    assert (result.cause, result.http_status) == ("proxy_denied", None), "the 302 of the first hop is not left over"


def test_a_connection_that_is_closed_without_an_answer_stays_a_network_error(proxy):
    def answer(line):
        return EMPTY_ROBOTS if line.split(" ")[1].endswith("/robots.txt") else None

    result = fetcher_through(proxy(answer).url).fetch("http://site.example/page")
    assert (result.outcome, result.cause) == ("failed", "network")


def test_a_proxy_that_is_not_there_stays_a_network_error(proxy):
    gone = proxy(lambda line: None)
    gone.close()
    result = fetcher_through(gone.url, FetchConfig(min_interval=0.0, retries=0)).fetch("http://site.example/page")
    assert result.cause in ("network", "robots_unreachable"), "robots.txt is asked first and is 'unreachable'"
    assert result.cause != "proxy_denied"


# ----------------------------------------------------------------------------------------------------- HTTPS (CONNECT)
def test_a_refused_connect_is_proxy_denied(proxy):
    fake = proxy(lambda line: DENIED)
    result = fetcher_through(fake.url).fetch("https://site.example/page")
    assert (result.outcome, result.cause, result.cause_detail) == ("blocked", "proxy_denied", "connect")
    assert fake.lines == ["CONNECT site.example:443 HTTP/1.1"], "asked once: a refusal is not tried again"


def test_a_connect_that_the_proxy_could_not_make_is_not_a_refusal(proxy):
    """502: the name did not resolve or the upstream did not answer. That is robots.txt 'unreachable', as for any other failure."""
    result = fetcher_through(proxy(lambda line: BAD_GATEWAY).url).fetch("https://site.example/page")
    assert result.cause == "robots_unreachable" and result.cause != "proxy_denied"


def test_httpx_reports_a_refused_connect_as_a_proxy_error_with_the_status():
    """What the fetcher relies on: not an assumption about httpx, the exception it really raises."""
    refused = FakeProxy(lambda line: DENIED)
    try:
        client = httpx.Client(proxy=refused.url, timeout=5.0)
        with pytest.raises(httpx.ProxyError) as caught:
            client.get("https://site.example/")
        assert str(caught.value).startswith("403")
    finally:
        refused.close()


def test_a_proxy_error_while_the_page_is_asked_for_is_proxy_denied_when_it_says_403():
    """The page request itself (robots.txt was allowed): the transport raises, as httpx does for a refused CONNECT."""
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        raise httpx.ProxyError("403 Forbidden", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    seen = []
    result = HttpFetcher(CONFIG, client=client, sleep=lambda s: seen.append(s)).fetch("https://site.example/page")
    assert (result.cause, result.cause_detail, seen) == ("proxy_denied", "connect", []), "no retry, so no pause either"


def test_a_proxy_error_that_is_not_403_is_a_network_error():
    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        raise httpx.ProxyError("502 Bad Gateway", request=request)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    result = HttpFetcher(FetchConfig(min_interval=0.0, retries=0), client=client).fetch("https://site.example/page")
    assert result.cause == "network"
