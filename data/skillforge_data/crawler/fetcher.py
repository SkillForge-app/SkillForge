"""DE-04: the polite fetcher (httpx).

Per URL: robots.txt check, per-host rate limit, an identified User-Agent, a timeout, a size limit, redirects that are
checked hop by hop, retries with backoff, and conditional GET. A URL that robots.txt forbids is never requested.
`PageFetcher` is the interface; a Playwright fetcher for pages that need JavaScript would implement it (TODO).
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable, Container
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Literal, Protocol
from urllib.parse import urljoin, urlsplit

import httpx

from ..urls import host_key
from .ratelimit import HostRateLimiter
from .robots import RobotsPolicy, RobotsResponse

logger = logging.getLogger("skillforge_data.crawler")

USER_AGENT = "SkillForgeBot/0.1 (+https://github.com/SkillForge-app/SkillForge; knowledge collection for agent skills)"
MAX_BYTES = 20 * 1024 * 1024            # 20 MB, the limit proposed in docs/object-storage.md
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
ROBOTS_MAX_REDIRECTS = 5                 # RFC 9309: follow at least five consecutive redirects
PROXY_DENIED_HEADER = "x-skillforge-proxy"   # egress_proxy.py answers every policy refusal with 403 and `X-SkillForge-Proxy: denied`
ROBOTS_MAX_BYTES = 512 * 1024            # a bigger robots.txt is "unavailable": the origin is not crawled (RFC 9309 asks for 500 KiB at least)

Outcome = Literal["ok", "not_modified", "blocked", "too_large", "failed"]
# Why a result is not "ok" or "not_modified", for code. The text in `error` is for people and may change.
Cause = Literal[
    "bad_url", "denylist",                                         # nothing was requested
    "proxy_denied",                                                # the egress proxy (OPS-09) refused: 403 + X-SkillForge-Proxy: denied
    "robots_disallowed", "robots_refused", "robots_unreachable",   # robots.txt: forbidden, 401/403, rules unknown
    "timeout", "network", "http_status",                           # the page request (the status is in `http_status`)
    "redirect_loop", "too_many_redirects", "bad_redirect",
    "too_large",
]


@dataclass(frozen=True)
class FetchConfig:
    user_agent: str = USER_AGENT
    timeout: float = 15.0                 # seconds, for connect and for each read
    max_bytes: int = MAX_BYTES
    max_redirects: int = 5
    retries: int = 3                      # retries after the first try, for 429/5xx and network errors
    backoff_base: float = 1.0             # seconds; doubled on every retry
    max_wait: float = 60.0                # longest pause we accept; a Retry-After above it fails the page
    min_interval: float = 1.0             # seconds between two requests to one host
    denylist: frozenset[str] = frozenset()   # hosts we must not fetch (terms of service review: manual decision)

    deny_list_file: str | None = None        # the file remove-url writes; None: takedown.DENY_LIST_ENV
    removed_urls: Container[str] | None = None   # what that file said when the run started: set by the crawler and the re-fetch job

    def __post_init__(self) -> None:
        # Host names do not depend on case, and the requested host is compared in lower case.
        object.__setattr__(self, "denylist", frozenset(host.lower() for host in self.denylist))

    def as_dict(self) -> dict[str, object]:
        """What goes into crawl_runs.config."""
        return {
            "user_agent": self.user_agent, "timeout": self.timeout, "max_bytes": self.max_bytes,
            "max_redirects": self.max_redirects, "retries": self.retries, "backoff_base": self.backoff_base,
            "min_interval": self.min_interval, "denylist": sorted(self.denylist),
        }


@dataclass(frozen=True)
class Validators:
    etag: str | None = None
    last_modified: str | None = None


@dataclass
class FetchResult:
    url: str                                  # the URL that was asked for
    outcome: Outcome
    final_url: str | None = None              # after redirects
    http_status: int | None = None
    content: bytes = b""
    content_type: str | None = None
    validators: Validators = field(default_factory=Validators)
    robots_allowed: bool | None = None        # of the last hop checked; None: not consulted, or its rules are unknown
    robots_checked_at: datetime | None = None
    error: str | None = None
    redirects: list[str] = field(default_factory=list)
    cause: Cause | None = None
    cause_detail: str | None = None           # for example the robots.txt status, "timeout", or the exception's name


class PageFetcher(Protocol):
    def fetch(self, url: str, validators: Validators | None = None) -> FetchResult: ...


class HttpFetcher:
    def __init__(
        self,
        config: FetchConfig | None = None,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] | None = None,
        url_denied: Callable[[str], bool] | None = None,      # single URLs that were removed (takedown.UrlDenyList)
    ) -> None:
        config = config or FetchConfig()
        self.config = config
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(config.timeout), follow_redirects=False,
            headers={"User-Agent": config.user_agent, "Accept": "text/html,text/markdown,text/plain;q=0.9,*/*;q=0.5"},
        )
        self._sleep = sleep
        self._limiter = HostRateLimiter(config.min_interval, clock=clock, sleep=sleep)
        self._robots = RobotsPolicy(self._fetch_robots, clock=clock)
        self._now = now or (lambda: datetime.now().astimezone())
        self._url_denied = url_denied

    def close(self) -> None:
        self._client.close()

    def use_removed_urls(self, removed: Container[str]) -> None:
        """The removed URLs of this run: neither asked for nor reached by a redirect."""
        self.config = replace(self.config, removed_urls=removed)

    # --- robots.txt -----------------------------------------------------------------------------------------
    def _fetch_robots(self, origin: str) -> RobotsResponse:
        """<origin>/robots.txt, rate-limited like any other request (no retries: errors mean disallow).

        Follows up to ROBOTS_MAX_REDIRECTS redirects (RFC 9309). More than that, a redirect loop, a redirect without a Location, a
        redirect to something that is not http(s) or to a deny-listed host all count as "request failed" (status None).
        A redirect to another host is followed but logged and returned in `RobotsResponse.redirects`.
        """
        current = f"{origin}/robots.txt"
        followed: list[str] = []
        seen = {current}
        while True:
            self._limiter.wait(host_key(current))
            try:
                request = self._client.build_request("GET", current, headers={"Accept": "text/plain"})
                response = self._client.send(request, stream=True)
            except httpx.HTTPError as exc:
                logger.warning("robots.txt of %s not reachable (%s): %s", origin, current, exc)
                return RobotsResponse(None, redirects=tuple(followed), note=_robots_note(exc))
            if _proxy_denied(response):
                response.close()
                return RobotsResponse(None, redirects=tuple(followed), note=PROXY_DENIED_NOTE)
            if response.status_code not in REDIRECT_STATUSES:
                break
            location = response.headers.get("location")
            response.close()
            target = urljoin(current, location) if location else None
            parts = urlsplit(target) if target else None
            try:
                host_key(target) if target else None
            except ValueError:                           # not http(s), no host, or a bad port
                parts = None
            if not parts or parts.scheme not in ("http", "https") or not parts.hostname:
                logger.warning("robots.txt of %s: redirect without a usable Location from %s", origin, current)
                return RobotsResponse(None, redirects=tuple(followed), note="bad redirect")
            if parts.hostname.lower() in self.config.denylist:
                logger.warning("robots.txt of %s: redirect to deny-listed host %s", origin, parts.hostname)
                return RobotsResponse(None, redirects=tuple(followed), note="redirect to a denied host")
            if len(followed) >= ROBOTS_MAX_REDIRECTS or target in seen:
                why = "a redirect loop" if target in seen else f"more than {ROBOTS_MAX_REDIRECTS} redirects"
                logger.warning("robots.txt of %s: %s, treated as unavailable", origin, why)
                note = "redirect loop" if target in seen else "too many redirects"
                return RobotsResponse(None, redirects=tuple(followed), note=note)
            if host_key(target) != host_key(current):
                logger.warning("robots.txt of %s redirects to another host: %s", origin, target)
            followed.append(target)
            seen.add(target)
            current = target
        try:
            if response.status_code != 200:
                return RobotsResponse(response.status_code, "", tuple(followed))
            body = _read_limited(response, ROBOTS_MAX_BYTES)
            if body is None:
                # We cannot read the whole file, so we do not know the rules: not "no rules". The origin is not crawled for a while.
                logger.warning("robots.txt of %s is larger than %d bytes: treated as unavailable, the origin is not crawled",
                               origin, ROBOTS_MAX_BYTES)
                return RobotsResponse(None, redirects=tuple(followed), note="too large")
            return RobotsResponse(200, _decode(body, response.encoding), tuple(followed))
        except httpx.HTTPError as exc:
            logger.warning("robots.txt of %s could not be read (%s): %s", origin, current, exc)
            return RobotsResponse(None, redirects=tuple(followed), note=_robots_note(exc))
        finally:
            response.close()

    # --- one URL --------------------------------------------------------------------------------------------
    def fetch(self, url: str, validators: Validators | None = None) -> FetchResult:
        result = FetchResult(url=url, outcome="failed")
        current = url
        for hop in range(self.config.max_redirects + 1):
            result.http_status = None                 # a status belongs to the hop that gave it, never to a later one
            parts = urlsplit(current)
            try:
                host_key(current)
            except ValueError:
                result.error = f"not an http(s) URL: {current}"
                result.cause = "bad_redirect" if hop else "bad_url"
                return result
            if parts.hostname.lower() in self.config.denylist:
                result.outcome, result.error = "blocked", f"host {parts.hostname} is on the deny-list"
                result.cause = "denylist"
                result.robots_allowed = result.robots_checked_at = None
                return result
            removed = self.config.removed_urls
            if (removed is not None and current in removed) or (self._url_denied is not None and self._url_denied(current)):
                # before robots.txt: no request at all
                result.outcome, result.error = "blocked", "the URL is on the deny-list"      # never the URL itself
                result.cause, result.cause_detail = "denylist", "url"
                result.robots_allowed = result.robots_checked_at = None
                return result
            verdict = self._robots.check(current)
            # About the URL we are at now. Unknown rules are not a "no": the source stays in the re-crawl schedule.
            if verdict.cause == "robots_unreachable":
                result.robots_allowed = result.robots_checked_at = None
            else:
                result.robots_allowed, result.robots_checked_at = verdict.allowed, self._now()
            if not verdict.allowed:
                result.outcome, result.error = "blocked", f"{verdict.reason}: {current}"
                result.cause, result.cause_detail = verdict.cause, verdict.detail
                if verdict.cause == "robots_unreachable" and verdict.detail == PROXY_DENIED_NOTE:
                    result.cause, result.cause_detail = "proxy_denied", _proxy_kind(current)
                return result      # the page itself is never requested
            response = self._get_with_retries(current, validators if hop == 0 else None, result)
            if response is None:
                return result
            result.http_status = response.status_code
            if response.status_code in REDIRECT_STATUSES:
                location = response.headers.get("location")
                response.close()
                if not location:
                    result.error = f"redirect without Location from {current}"
                    result.cause = "bad_redirect"
                    return result
                current = urljoin(current, location)
                result.redirects.append(current)
                continue
            return self._finish(response, current, result)
        result.error = f"more than {self.config.max_redirects} redirects from {url}"
        # Told apart only here: one repeat can be a site that sets a cookie and then answers, so it is still followed.
        visited = [url, *result.redirects]
        result.cause = "redirect_loop" if len(set(visited)) < len(visited) else "too_many_redirects"
        return result

    def _get_with_retries(self, url: str, validators: Validators | None, result: FetchResult) -> httpx.Response | None:
        headers = {}
        if validators and validators.etag:
            headers["If-None-Match"] = validators.etag
        if validators and validators.last_modified:
            headers["If-Modified-Since"] = validators.last_modified
        host = host_key(url)
        delay = self._robots.crawl_delay(url)
        for attempt in range(self.config.retries + 1):
            self._limiter.wait(host, delay)
            try:
                request = self._client.build_request("GET", url, headers=headers)
                response = self._client.send(request, stream=True)
            except httpx.HTTPError as exc:
                if _proxy_refused_connect(exc):               # https: the proxy refused CONNECT. Policy, so never tried again
                    _proxy_denied_result(result, url)
                    return None
                _request_failed(result, exc)
                if attempt == self.config.retries:
                    return None
                self._sleep(self._backoff(attempt, None))
                continue
            result.error = result.cause = result.cause_detail = None      # an answer arrived: forget the earlier attempt
            if _proxy_denied(response):                               # http: the proxy's 403, not the site's
                response.close()
                _proxy_denied_result(result, url)
                return None
            if response.status_code in RETRY_STATUSES and attempt < self.config.retries:
                retry_after = _retry_after_seconds(response.headers.get("retry-after"), self._now())
                response.close()
                if retry_after is not None and retry_after > self.config.max_wait:
                    # The server wants a longer pause than we accept: do not hammer it and do not wait for minutes. The page fails in
                    # this run (counted in pages_failed with this reason); the re-crawl schedule (DE-09) picks it up again later.
                    result.http_status = response.status_code
                    result.error = (f"HTTP {response.status_code} for {url}: the server asked to wait {retry_after:.0f}s "
                                    f"(more than max_wait {self.config.max_wait:.0f}s), not retried")
                    result.cause, result.cause_detail = "http_status", str(response.status_code)
                    logger.warning("%s", result.error)
                    return None
                self._sleep(self._backoff(attempt, retry_after))
                continue
            return response
        return None

    def _backoff(self, attempt: int, retry_after: float | None) -> float:
        wait = retry_after if retry_after is not None else self.config.backoff_base * (2 ** attempt)
        return min(wait, self.config.max_wait)

    def _finish(self, response: httpx.Response, url: str, result: FetchResult) -> FetchResult:
        try:
            result.final_url = url
            status = response.status_code
            result.validators = Validators(response.headers.get("etag"), response.headers.get("last-modified"))
            if status == 304:
                result.outcome = "not_modified"
                return result
            if status != 200:
                result.error = f"HTTP {status} for {url}"
                result.cause, result.cause_detail = "http_status", str(status)
                return result            # outcome stays 'failed'; 4xx are not retried
            declared = response.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > self.config.max_bytes:
                result.outcome, result.error = "too_large", f"Content-Length {declared} is over {self.config.max_bytes}"
                result.cause = "too_large"
                return result
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > self.config.max_bytes:
                    result.outcome, result.error = "too_large", f"body is over {self.config.max_bytes} bytes"
                    result.cause = "too_large"
                    return result
            result.outcome, result.content = "ok", bytes(body)
            result.content_type = response.headers.get("content-type")
            return result
        except httpx.HTTPError as exc:
            result.outcome = "failed"
            _request_failed(result, exc)
            return result
        finally:
            response.close()


PROXY_DENIED_NOTE = "proxy denied"


def _proxy_denied(response: httpx.Response) -> bool:
    """The egress proxy's own refusal (a plain request): 403 with its header. A site's 403 does not carry it."""
    return response.status_code == 403 and response.headers.get(PROXY_DENIED_HEADER, "").lower() == "denied"


def _proxy_refused_connect(exc: httpx.HTTPError) -> bool:
    """A refused CONNECT: httpx raises ProxyError with the proxy's status first in the message ("403 Forbidden").
    The proxy answers 403 for a refusal and 502 when it could not reach the host: only 403 is a refusal."""
    return isinstance(exc, httpx.ProxyError) and str(exc).startswith("403")


def _proxy_kind(url: str) -> str:
    return "connect" if urlsplit(url).scheme == "https" else "http"


def _proxy_denied_result(result: FetchResult, url: str) -> None:
    result.http_status = None                                     # the 403 is the proxy's, not the page's
    result.error = f"the egress proxy refused the request for {url}"
    result.cause, result.cause_detail = "proxy_denied", _proxy_kind(url)


def _request_failed(result: FetchResult, exc: httpx.HTTPError) -> None:
    result.error = f"{type(exc).__name__}: {exc}"
    result.cause = "timeout" if isinstance(exc, httpx.TimeoutException) else "network"
    result.cause_detail = type(exc).__name__


def _robots_note(exc: httpx.HTTPError) -> str:
    if _proxy_refused_connect(exc):
        return PROXY_DENIED_NOTE
    return "timeout" if isinstance(exc, httpx.TimeoutException) else "network error"


def _read_limited(response: httpx.Response, limit: int) -> bytes | None:
    """The body of a streamed response, or None as soon as it is longer than `limit` bytes (the rest is never read)."""
    body = bytearray()
    for chunk in response.iter_bytes():
        body.extend(chunk)
        if len(body) > limit:
            return None
    return bytes(body)


def _decode(body: bytes, encoding: str | None) -> str:
    try:
        return body.decode(encoding or "utf-8", errors="replace")
    except LookupError:                           # an encoding name Python does not know
        return body.decode("utf-8", errors="replace")


def _retry_after_seconds(value: str | None, now: datetime) -> float | None:
    """Retry-After (RFC 9110, 10.2.3): a number of seconds or an HTTP-date. A date in the past means 0; garbage means None."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:                     # "-0000" or a date without a zone: HTTP-dates are GMT
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - now).total_seconds())
