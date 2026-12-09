"""The re-fetch job before a rebuild: get back the raw HTML of current pages that no longer have it.

Design: docs/proposals/de-refetch-job.md. It does step 2 of the rebuild only. **There is no swap here, and the job removes nothing:** a page
that failed permanently is listed in `report.permanent`, and leaving it out of the rebuilt set is the rebuild's step.

One call is one round: every page that is not settled and may be tried again is fetched once. A temporary failure gets `MAX_ATTEMPTS` rounds,
at least `MIN_GAP` apart; the job never sleeps for them. The caller runs it again with the returned `state` (it goes to JSON and back), so
no schema change is needed. The base of the percentage is the list of pages taken on the first round.

`dry_run=True` (the default) writes nothing to the database or to storage. **It does request the pages**, through the fetcher it is given.

By AI's decisions (29 November): permanent = 404, 410, robots.txt forbids the page; temporary = timeout, 5xx, 429, robots.txt unreachable
(a network error counts with the timeout, as in the proposal). 5 December: robots.txt answered 401 or 403 is permanent too, and every other
way of not getting robots.txt is temporary. 7 December: 401 or 403 on the page itself is permanent for that page. Everything else is
**undecided** (open questions of the proposal): it is listed, neither removed nor retried.

**The switch stops** (`report.stop_rule`) in four cases only (Zaid, review of PR #82, 7 December). For a host with 3 or more pages that needed
a re-fetch, when all of them (1) failed temporarily, (2) answered 404 or 410, or (3) answered 401 or 403; in (2) and (3) its pages are in
`report.held`, not in `report.permanent`. And (4) when more than 5% fail temporarily. Pages that robots.txt removes are decided first and are
not part of these counts. What the rules do not cover is in `report.open_cases`.

The rate limit lives inside one fetcher, so do not run this job beside the crawler on the same hosts.
"""
from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit

import psycopg

from .crawler.fetcher import FetchConfig, FetchResult, PageFetcher
from .interfaces import NormaliseUrl
from .pipeline.process import RawPage
from .storage.base import BUCKET_RAW, ObjectStorage
from .storage.keys import raw_key
from .store import bump_crawl_run, finish_crawl_run, start_crawl_run
from .takedown import give_to_fetcher, load_removed_urls

logger = logging.getLogger("skillforge_data.refetch")

MAX_ATTEMPTS = 3
ATTEMPT_WINDOW = timedelta(hours=24)
MIN_GAP = timedelta(minutes=10)          # an unreachable robots.txt is remembered for 10 minutes
STOP_PERCENT = 5                         # "more than 5%" of the pages that needed a re-fetch
SITE_MIN_PAGES = 3                       # fewer pages than this on a host: only the rules of a single page
ROBOTS_CAUSES = ("robots_disallowed", "robots_refused")      # robots.txt removes the page: decided before the site rules
SITE_STOPS = {
    "temporary": "every page fails temporarily",
    "gone": "every page answers 404/410 (the site may have moved): nothing is removed",
    "refused": "every page answers 401/403 (the crawler may be blocked): nothing is removed",
}
REMOVED_URL = "(removed URL)"            # what the state, the report and crawl_runs keep instead of a URL that was removed

Kind = Literal["ok", "permanent", "temporary", "undecided"]


def classify(result: FetchResult) -> Kind:
    if result.outcome == "ok":
        return "ok"
    if result.cause in ROBOTS_CAUSES:
        return "permanent"
    if result.cause in ("robots_unreachable", "timeout", "network"):
        return "temporary"
    if result.cause == "http_status" and result.http_status is not None:
        if result.http_status in (401, 403, 404, 410):
            return "permanent"
        if result.http_status == 429 or 500 <= result.http_status < 600:
            return "temporary"
    return "undecided"


@dataclass(frozen=True)
class Page:
    url: str                              # the canonical URL, as stored
    host: str
    content_hash: str
    license: str
    license_source: str
    group: str                            # "visible", "rejected" or "duplicate"
    document_id: str
    source_id: str
    domains: tuple[str, ...] = ()


@dataclass
class PageState:
    page: Page
    attempts: int = 0
    first_attempt: str | None = None      # ISO 8601
    last_attempt: str | None = None
    # None: not settled. Else "same", "changed", "permanent", "temporary", "undecided" or "not_stored".
    result: str | None = None
    reason: str = ""
    http_status: int | None = None
    asked_url: str | None = None
    asked_original: bool = False
    final_url: str | None = None
    late: bool = False                    # the attempts were spread over more than ATTEMPT_WINDOW
    cause: str | None = None              # FetchResult.cause and cause_detail of the last attempt
    cause_detail: str | None = None
    refused_by: str | None = None         # the host whose robots.txt closes the whole site, also after a redirect

    @property
    def url(self) -> str:
        return self.page.url


@dataclass
class RefetchState:
    dry_run: bool
    pages: list[PageState] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=1, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> RefetchState:
        data = json.loads(text)
        pages = []
        for item in data["pages"]:
            page = item.pop("page")
            pages.append(PageState(page=Page(**{**page, "domains": tuple(page["domains"])}), **item))
        return cls(dry_run=data["dry_run"], pages=pages)


@dataclass
class RefetchReport:
    dry_run: bool
    needed: int
    same: list[PageState]
    changed: list[PageState]
    permanent: list[PageState]
    temporary: list[PageState]            # still failing after MAX_ATTEMPTS
    pending: list[PageState]              # temporary so far, with attempts left
    undecided: list[PageState]
    not_stored: list[PageState]           # fetched, but storing or processing failed
    redirected: list[PageState]
    temporary_percent: float
    failed_sites: dict[str, str]          # host -> why it stops the switch
    stop_rule: bool                       # more than 5% failing temporarily, or a site in failed_sites: ask AI before any switch
    complete: bool                        # no page is waiting for another attempt
    warnings: list[str]
    held: list[PageState]                 # answered as gone or refused, but their whole site did: not to be removed
    removed_sites: dict[str, str]         # host -> why robots.txt removes it
    open_cases: list[str]                 # what the rules do not cover: for a person to decide


def pages_needing_refetch(conn: psycopg.Connection, storage: ObjectStorage | None) -> list[Page]:
    """Current web pages (accepted, rejected and duplicates) whose raw object is gone.

    A raw object that still exists is not fetched again, even when it is about to expire: uploading the same key does not restart its
    30 days, so it has to be copied instead. SKILL.md and repository files are not taken: this fetcher does not collect them.
    """
    rows = conn.execute(
        """
        SELECT s.url, s.host, d.content_hash, d.license, s.license_source, d.quality_ok, d.duplicate_of IS NOT NULL,
               d.id::text, s.id::text, d.raw_object_key,
               ARRAY(SELECT sd.skill_domain FROM knowledge.source_domains sd WHERE sd.source_id = s.id ORDER BY 1)
        FROM knowledge.documents d JOIN knowledge.sources s ON s.id = d.source_id
        WHERE d.is_current AND s.source_type = 'web_page'
        ORDER BY s.url
        """
    ).fetchall()
    pages = []
    for url, host, content_hash, license_, license_source, quality_ok, duplicate, document_id, source_id, key, domains in rows:
        if key is not None and (storage is None or storage.exists(BUCKET_RAW, key)):
            continue
        group = "rejected" if not quality_ok else "duplicate" if duplicate else "visible"
        pages.append(Page(url, host, content_hash, license_, license_source, group, document_id, source_id, tuple(domains)))
    return pages


def run_refetch(
    conn: psycopg.Connection,
    storage: ObjectStorage | None,
    fetcher: PageFetcher,
    *,
    now: datetime,
    config: FetchConfig,
    pipeline_version: str,
    dry_run: bool = True,
    state: RefetchState | None = None,
    on_changed: Callable[[RawPage], object] | None = None,
    original_urls: Mapping[str, str] | None = None,
    min_gap: timedelta = MIN_GAP,
    normalise_url: NormaliseUrl | None = None,
) -> tuple[RefetchState, RefetchReport]:
    """One round. `on_changed` is the normal pipeline with the **old** AI code, for a page whose content is not what was stored.

    `original_urls` maps a canonical URL to the URL that was crawled (AI's crawl_list()); without it the canonical URL is asked.
    The list of removed URLs is read once, here (`config.deny_list_file` or `SKILLFORGE_DENY_LIST`); `normalise_url` compares with it
    (default: AI's). Without the list nothing is fetched (`takedown.DenyListError`).
    """
    if not dry_run and (storage is None or on_changed is None):
        raise ValueError("applying needs storage and on_changed (the pipeline for pages whose content changed)")
    removed = load_removed_urls(normalise_url, config.deny_list_file)
    give_to_fetcher(fetcher, removed)
    if state is None:
        state = RefetchState(dry_run, [PageState(page) for page in pages_needing_refetch(conn, storage)])
    elif state.dry_run != dry_run:
        raise ValueError("this state is from a dry run: start a new one to apply" if state.dry_run
                         else "this state is from a run that applied changes: it cannot be continued as a dry run")

    due = [item for item in state.pages
           if item.result is None and (item.last_attempt is None or now - datetime.fromisoformat(item.last_attempt) >= min_gap)]
    originals = original_urls or {}
    run_id = None
    if due and not dry_run:
        run_id = start_crawl_run(conn, user_agent=config.user_agent, pipeline_version=pipeline_version,
                                 config={**config.as_dict(), "job": "refetch"})
    failures = 0
    for item in due:
        counter = _attempt(conn, storage, fetcher, item, now, originals, pipeline_version, run_id, on_changed, removed)
        failures += counter == "pages_failed"
        if run_id is not None and counter is not None:
            bump_crawl_run(conn, run_id, counter, f"{item.url}: {item.reason}" if item.reason else None)
    if run_id is not None:
        status = "succeeded" if not failures else "partial" if failures < len(due) else "failed"
        finish_crawl_run(conn, run_id, status)
    return state, _report(state)


def _attempt(conn, storage, fetcher, item, now, originals, pipeline_version, run_id, on_changed, removed) -> str | None:
    """Fetch one page, settle it if possible, and return the crawl_runs counter to add to (None: nothing to count)."""
    item.asked_original = item.url in originals
    item.asked_url = originals.get(item.url, item.url)
    item.attempts += 1
    item.first_attempt = item.first_attempt or now.isoformat()
    item.last_attempt = now.isoformat()
    item.late = now - datetime.fromisoformat(item.first_attempt) > ATTEMPT_WINDOW
    try:
        if item.url in removed or item.asked_url in removed:        # removed: not even handed to the fetcher
            fetched = FetchResult(url=item.asked_url, outcome="blocked", cause="denylist", cause_detail="url",
                                  error="the URL is on the deny-list")
        else:
            fetched = fetcher.fetch(item.asked_url)                 # no validators: a 304 would bring no content
    except Exception as exc:
        logger.exception("re-fetch of %s failed", item.url)
        item.result, item.reason = "undecided", f"{type(exc).__name__}: {exc}"
        return "pages_failed"
    kind = classify(fetched)
    item.reason = "" if kind == "ok" else fetched.error or f"outcome {fetched.outcome}"
    item.http_status = fetched.http_status
    item.final_url = fetched.final_url
    item.cause, item.cause_detail = fetched.cause, fetched.cause_detail
    if fetched.cause == "robots_refused" or (fetched.cause, fetched.cause_detail) == ("robots_disallowed", "site"):
        item.refused_by = urlsplit(fetched.redirects[-1] if fetched.redirects else item.asked_url).hostname
    if fetched.cause_detail == "url":                               # on the deny-list of removed URLs: keep nothing that names it
        item.page = replace(item.page, url=REMOVED_URL)
        item.asked_url = item.final_url = None
    counter = "pages_blocked" if fetched.outcome == "blocked" else "pages_failed"
    if kind in ("permanent", "undecided"):
        item.result = kind
        return counter
    if kind == "temporary":
        if item.attempts >= MAX_ATTEMPTS:
            item.result = "temporary"
        return counter

    same = hashlib.sha256(fetched.content).hexdigest() == item.page.content_hash
    item.result = "same" if same else "changed"
    if run_id is None:                                              # dry run: report, write nothing
        return None
    try:
        if same:
            _restore_raw(conn, storage, item.page, fetched, now, pipeline_version, run_id)
            return "pages_unchanged"
        page = item.page
        handled = on_changed(RawPage(
            url=item.asked_url, content=fetched.content, fetched_at=now, domains=page.domains, http_status=fetched.http_status,
            content_type=fetched.content_type, license=page.license, license_source=page.license_source, crawl_run_id=run_id,
        ))
        if getattr(handled, "status", handled) == "failed":
            item.result, item.reason = "not_stored", str(getattr(handled, "error", "processing failed"))
            return None                                             # process_document counted it in crawl_runs
        return "pages_fetched"
    except Exception as exc:
        logger.exception("re-fetch of %s: not stored", item.url)
        item.result, item.reason = "not_stored", f"{type(exc).__name__}: {exc}"
        return "pages_failed"


def _restore_raw(conn, storage, page: Page, fetched: FetchResult, now, pipeline_version, run_id) -> None:
    """Same content as stored: put the raw object back and point the document to it. Chunks are not touched."""
    key = raw_key(page.host, page.content_hash, fetched.content_type)
    storage.put(BUCKET_RAW, key, fetched.content, content_type=fetched.content_type, metadata={
        "source-url": page.url, "crawl-run-id": str(run_id), "fetched-at": now.isoformat(),
    })
    with conn.transaction():
        conn.execute(
            "SELECT knowledge.record_document_version(%s::uuid, %s, %s, NULL, %s, "
            "(SELECT pipeline_version FROM knowledge.documents WHERE id = %s::uuid), %s, %s, %s)",
            (page.source_id, page.content_hash, now, page.license, page.document_id, run_id, fetched.http_status, key),
        )


def _report(state: RefetchState) -> RefetchReport:
    by_result: dict[str | None, list[PageState]] = {}
    for item in state.pages:
        by_result.setdefault(item.result, []).append(item)
    same, changed, permanent, temporary, undecided, not_stored = (
        by_result.get(name, []) for name in ("same", "changed", "permanent", "temporary", "undecided", "not_stored"))
    pending = by_result.get(None, [])
    needed = len(state.pages)
    hosts: dict[str, list[PageState]] = {}
    for item in state.pages:
        hosts.setdefault(item.page.host or urlsplit(item.url).hostname or "", []).append(item)

    # robots.txt first: what it removes is not counted again by the site rules or by the percentage.
    removed_sites: dict[str, str] = {}
    open_cases: list[str] = []
    robots_removed = [i for i in permanent if i.cause in ROBOTS_CAUSES]
    for item in robots_removed:
        if item.cause == "robots_refused":
            removed_sites[item.refused_by or item.page.host] = f"robots.txt refused with {item.cause_detail}"
        elif item.cause_detail == "site":
            removed_sites[item.refused_by or item.page.host] = "robots.txt rules disallow the whole site"

    failed_sites: dict[str, str] = {}
    held: list[PageState] = []
    for host, items in sorted(hosts.items()):
        if removed_sites.get(host) and any(i.result in ("same", "changed") for i in items):
            open_cases.append(f"{host}: robots.txt closes the site although other pages of it worked: what happens to those is not said")
        rest = [i for i in items if i.cause not in ROBOTS_CAUSES]
        if len(rest) < SITE_MIN_PAGES or any(i.result is None for i in rest):
            continue
        kinds = {_failure(i) for i in rest}
        if len(kinds) == 1 and None not in kinds:
            kind = kinds.pop()
            failed_sites[host] = SITE_STOPS[kind]
            if kind != "temporary":
                held.extend(rest)
        elif all(i.result == "undecided" for i in rest):
            open_cases.append(f"{host}: every page failed in a way the rules do not cover: the switch is not stopped for it")
    kept = {id(i) for i in held}
    permanent = [i for i in permanent if id(i) not in kept]

    base = needed - len(robots_removed)
    percent = 100 * len(temporary) / base if base else 0
    over = 100 * len(temporary) > STOP_PERCENT * base               # whole numbers: exactly 5% is not "more than"

    warnings = []
    if over:
        warnings.append(f"{len(temporary)} of {base} pages ({percent:.1f}%) still fail temporarily: more than {STOP_PERCENT}%")
    warnings.extend(f"{host}: {why}" for host, why in failed_sites.items())
    warnings.extend(f"{host}: {why}; its pages are listed for removal" for host, why in sorted(removed_sites.items()))
    warnings.extend(f"open: {case}" for case in open_cases)
    if pending:
        warnings.append(f"{len(pending)} page(s) wait for another attempt: the result is not final")
    if undecided:
        warnings.append(f"{len(undecided)} page(s) failed in a way nobody has decided about: listed, not removed, not retried")
    if not_stored:
        warnings.append(f"{len(not_stored)} page(s) were fetched but not stored or processed")
    canonical_404 = sum(i.http_status in (404, 410) and not i.asked_original for i in [*permanent, *held])
    if canonical_404:
        warnings.append(f"{canonical_404} page(s) answered 404/410 on the canonical URL only (no original URL known): do not trust it")
    late = sum(i.late for i in state.pages)
    if late:
        warnings.append(f"{late} page(s) had their attempts spread over more than 24 hours")
    redirected = [i for i in state.pages if i.final_url and i.asked_url and i.final_url != i.asked_url]
    return RefetchReport(
        state.dry_run, needed, same, changed, permanent, temporary, pending, undecided, not_stored, redirected,
        percent, failed_sites, stop_rule=over or bool(failed_sites), complete=not pending, warnings=warnings,
        held=held, removed_sites=removed_sites, open_cases=open_cases,
    )


def _failure(item: PageState) -> str | None:
    """Which kind of failed site a settled page speaks for (a key of SITE_STOPS), or None."""
    if item.result == "temporary":
        return "temporary"
    if item.result == "permanent" and item.cause == "http_status":
        return "gone" if item.http_status in (404, 410) else "refused"
    return None
