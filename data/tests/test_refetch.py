"""The re-fetch job before a rebuild (docs/proposals/de-refetch-job.md, without the swap). A fake fetcher: no site is contacted."""
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fakes import (
    T0,
    FakeEmbed,
    FakeExtract,
    fake_config,
    fake_normalise_url,
    page_bytes,
)

from skillforge_data.crawler import FetchConfig, FetchResult, HttpFetcher
from skillforge_data.pipeline.process import process_document
from skillforge_data.refetch import (
    Page,
    PageState,
    RefetchState,
    classify,
    pages_needing_refetch,
    run_refetch,
)
from skillforge_data.storage import BUCKET_RAW, MemoryStorage

CONFIG = fake_config()
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
OLD = page_bytes(("alpha one", "alpha two"), title="Guide A")
NEW = page_bytes(("bravo one", "bravo two"), title="Guide B")


def ok(content=OLD, final=None):
    return lambda url: FetchResult(url=url, outcome="ok", final_url=final or url, http_status=200, content=content,
                                   content_type="text/html")


def failed(cause, status=None, outcome="failed"):
    return lambda url: FetchResult(url=url, outcome=outcome, cause=cause, http_status=status, error=f"{cause} {status}")


GONE = failed("http_status", 404)
DOWN = failed("timeout")


class FakeFetcher:
    """`answers[url]` is a list used in order (the last one repeats); a URL that is not listed answers `default`."""

    def __init__(self, answers=None, default=None):
        self.answers = {url: list(items) for url, items in (answers or {}).items()}
        self.default = default or ok()
        self.asked: list[str] = []

    def fetch(self, url, validators=None):
        assert validators is None, "a re-fetch is never conditional"
        self.asked.append(url)
        items = self.answers.get(url)
        answer = self.default if not items else (items.pop(0) if len(items) > 1 else items[0])
        return answer(url)


class World:
    def __init__(self, db):
        self.db = db
        self.storage = MemoryStorage()

    def add(self, url, content=OLD, *, storage=None):
        """A processed page. Without `storage` it has no raw object, like a page whose raw HTML expired."""
        from skillforge_data.pipeline.process import RawPage

        page = RawPage(url=url, content=content, fetched_at=T0, domains=("technology/ai",), content_type="text/html")
        result = process_document(self.db, page, config=CONFIG, extract=FakeExtract(), embed=FakeEmbed(),
                                  normalise_url=fake_normalise_url, storage=storage)
        assert result.status in ("processed", "rejected"), result.error
        return result

    def handle_changed(self, page):
        return process_document(self.db, page, config=CONFIG, extract=FakeExtract(), embed=FakeEmbed(),
                                normalise_url=fake_normalise_url, storage=self.storage)

    def run(self, fetcher, *, at=NOW, apply=False, **kw):
        kw.setdefault("on_changed", self.handle_changed if apply else None)
        return run_refetch(self.db, self.storage, fetcher, now=at, dry_run=not apply, config=FetchConfig(),
                           pipeline_version="p1", **kw)

    def one(self, sql, *params):
        return self.db.execute(sql, params).fetchone()[0]

    def snapshot(self):
        return [self.db.execute(f"SELECT * FROM knowledge.{t} ORDER BY 1, 2").fetchall()
                for t in ("sources", "documents", "chunks", "crawl_runs")]


@pytest.fixture
def world(db):
    return World(db)


def urls(items):
    return [item.url for item in items]


# ------------------------------------------------------------------------------------------- classification
@pytest.mark.parametrize(
    ("answer", "kind"),
    [
        (ok(), "ok"),
        (failed("http_status", 404), "permanent"),
        (failed("http_status", 410), "permanent"),
        (failed("robots_disallowed", outcome="blocked"), "permanent"),
        (failed("timeout"), "temporary"),
        (failed("network"), "temporary"),
        (failed("http_status", 429), "temporary"),
        (failed("http_status", 500), "temporary"),
        (failed("http_status", 503), "temporary"),
        (failed("robots_unreachable", outcome="blocked"), "temporary"),
        (failed("robots_refused", 401, outcome="blocked"), "permanent"),     # robots.txt 401/403 (AI, 5 December)
        (failed("robots_refused", 403, outcome="blocked"), "permanent"),
        (failed("http_status", 401), "permanent"),                            # on the page itself (AI, 7 December)
        (failed("http_status", 403), "permanent"),
        # not decided by AI (questions 1 to 3 of the proposal): neither removed nor retried
        (failed("denylist", outcome="blocked"), "undecided"),
        (failed("http_status", 451), "undecided"),
        (failed("redirect_loop", 301), "undecided"),
        (failed("too_many_redirects", 301), "undecided"),
        (failed("bad_redirect", 301), "undecided"),
        (failed("too_large", 200, outcome="too_large"), "undecided"),
        (failed(None, 304, outcome="not_modified"), "undecided"),
    ],
)
def test_how_a_fetch_result_is_classified(answer, kind):
    assert classify(answer("https://a.example/p")) == kind


# ---------------------------------------------------------------------------------------------- which pages
def test_only_current_pages_without_their_raw_object_need_a_re_fetch(world):
    world.add("https://a.example/no-raw")
    world.add("https://a.example/has-raw", content=NEW, storage=world.storage)
    lost = world.add("https://a.example/lost-raw", content=page_bytes(("charlie",), title="C"), storage=world.storage)
    key = world.one("SELECT raw_object_key FROM knowledge.documents WHERE id = %s", lost.document_id)
    world.storage.delete(BUCKET_RAW, key)
    world.add("https://b.example/rejected", content=page_bytes(("delta",), title="D", reject=("too_short",)))
    world.add("https://a.example/changed", content=page_bytes(("old",), title="Old"))
    world.add("https://a.example/changed", content=page_bytes(("new",), title="New"), storage=world.storage)

    pages = pages_needing_refetch(world.db, world.storage)
    assert urls(pages) == ["https://a.example/lost-raw", "https://a.example/no-raw", "https://b.example/rejected"]
    assert [p.group for p in pages] == ["visible", "visible", "rejected"]
    assert pages[0].domains == ("technology/ai",)


# ------------------------------------------------------------------------------------------------ dry run
def test_dry_run_is_the_default_and_writes_nothing(world):
    world.add("https://a.example/same")
    world.add("https://a.example/other", content=page_bytes(("old",), title="Old"))
    world.add("https://a.example/gone", content=page_bytes(("gone",), title="Gone"))
    before = world.snapshot()
    fetcher = FakeFetcher({"https://a.example/other": [ok(NEW)], "https://a.example/gone": [GONE]})

    state, report = run_refetch(world.db, world.storage, fetcher, now=NOW, config=FetchConfig(), pipeline_version="p1")

    assert state.dry_run and report.dry_run
    assert world.snapshot() == before and list(world.storage.list(BUCKET_RAW)) == []
    assert (urls(report.same), urls(report.changed), urls(report.permanent)) == (
        ["https://a.example/same"], ["https://a.example/other"], ["https://a.example/gone"])


# --------------------------------------------------------------------------------------------------- apply
def test_the_same_content_puts_the_raw_page_back_and_leaves_the_chunks(world):
    first = world.add("https://a.example/p")
    chunks = world.db.execute("SELECT id FROM knowledge.chunks ORDER BY 1").fetchall()

    _, report = world.run(FakeFetcher(), apply=True)

    key, deleted_at, fetched_at = world.db.execute(
        "SELECT raw_object_key, raw_deleted_at, fetched_at FROM knowledge.documents WHERE id = %s", (first.document_id,)).fetchone()
    assert key and world.storage.get(BUCKET_RAW, key) == OLD and deleted_at is None and fetched_at == NOW
    assert world.db.execute("SELECT id FROM knowledge.chunks ORDER BY 1").fetchall() == chunks
    assert urls(report.same) == ["https://a.example/p"] and report.complete and not report.warnings
    assert world.db.execute("SELECT status, pages_unchanged, finished_at IS NOT NULL FROM knowledge.crawl_runs").fetchall() == [
        ("succeeded", 1, True)]


def test_other_content_goes_to_the_given_pipeline(world):
    world.add("https://a.example/p")
    _, report = world.run(FakeFetcher(default=ok(NEW)), apply=True)
    assert urls(report.changed) == ["https://a.example/p"]
    assert world.one("SELECT title FROM knowledge.documents WHERE is_current") == "Guide B"
    assert world.one("SELECT count(*) FROM knowledge.documents WHERE is_current AND raw_object_key IS NOT NULL") == 1


def test_a_pipeline_failure_is_reported_and_the_old_version_stays(world):
    world.add("https://a.example/p")

    class Failed:
        status, error = "failed", "the embedding service is down"

    _, report = world.run(FakeFetcher(default=ok(NEW)), apply=True, on_changed=lambda page: Failed())
    assert urls(report.not_stored) == ["https://a.example/p"] and report.changed == []
    assert any("not stored" in warning for warning in report.warnings)
    assert world.one("SELECT title FROM knowledge.documents WHERE is_current") == "Guide A"


def test_apply_needs_a_pipeline_for_changed_pages(world):
    world.add("https://a.example/p")
    fetcher = FakeFetcher()
    with pytest.raises(ValueError, match="on_changed"):
        world.run(fetcher, apply=True, on_changed=None)
    assert fetcher.asked == [], "nothing is requested before the arguments are checked"


# ----------------------------------------------------------------------------------- permanent and temporary
def test_a_permanent_failure_is_listed_for_removal_once_and_nothing_is_deleted(world):
    world.add("https://a.example/gone")
    world.add("https://a.example/fine", content=NEW)
    fetcher = FakeFetcher({"https://a.example/gone": [GONE]})
    state, report = world.run(fetcher, apply=True)
    state, report = world.run(fetcher, apply=True, state=state, at=NOW + HOUR)
    assert urls(report.permanent) == ["https://a.example/gone"] and fetcher.asked.count("https://a.example/gone") == 1
    assert world.one("SELECT count(*) FROM knowledge.sources") == 2, "removal is the rebuild's step, not this job's"


def test_a_temporary_failure_gets_three_attempts_at_least_ten_minutes_apart(world):
    world.add("https://a.example/slow")
    world.add("https://a.example/fine", content=NEW)
    fetcher = FakeFetcher({"https://a.example/slow": [DOWN]})

    state, report = world.run(fetcher)
    assert urls(report.pending) == ["https://a.example/slow"] and report.temporary == [] and not report.complete
    state, _ = world.run(fetcher, state=state, at=NOW + timedelta(minutes=9))
    assert fetcher.asked.count("https://a.example/slow") == 1, "too soon"
    state, _ = world.run(fetcher, state=state, at=NOW + HOUR)
    state, report = world.run(fetcher, state=state, at=NOW + 2 * HOUR)
    assert urls(report.temporary) == ["https://a.example/slow"] and report.pending == [] and report.complete
    state, report = world.run(fetcher, state=state, at=NOW + 3 * HOUR)
    assert fetcher.asked.count("https://a.example/slow") == 3, "no fourth attempt"
    assert report.temporary[0].attempts == 3
    assert fetcher.asked.count("https://a.example/fine") == 1, "a page that worked is not asked again"


def test_a_page_that_works_on_the_second_attempt_is_not_a_failure(world):
    world.add("https://a.example/p")
    fetcher = FakeFetcher({"https://a.example/p": [DOWN, ok()]})
    state, _ = world.run(fetcher, apply=True)
    _, report = world.run(fetcher, apply=True, state=state, at=NOW + HOUR)
    assert urls(report.same) == ["https://a.example/p"] and report.temporary == [] and report.temporary_percent == 0


def test_attempts_spread_over_more_than_24_hours_are_said_so(world):
    world.add("https://a.example/p")
    world.add("https://a.example/fine", content=NEW)
    fetcher = FakeFetcher({"https://a.example/p": [DOWN]})
    state, _ = world.run(fetcher)
    state, _ = world.run(fetcher, state=state, at=NOW + HOUR)
    _, report = world.run(fetcher, state=state, at=NOW + 25 * HOUR)
    assert any("24 hours" in warning for warning in report.warnings)


# ----------------------------------------------------------------------------------------------- stop rule
def _give_up(world, fetcher, **kw):
    state, report = world.run(fetcher, **kw)
    for hour in (1, 2):
        state, report = world.run(fetcher, state=state, at=NOW + hour * HOUR, **kw)
    return report


@pytest.mark.parametrize(("pages", "percent", "stops"), [(20, 5.0, False), (19, 100 / 19, True)])
def test_the_warning_is_for_more_than_five_percent(world, pages, percent, stops):
    for number in range(pages):
        world.add(f"https://a.example/{number:02d}", content=page_bytes((f"text {number}",), title=f"T{number}"))
    report = _give_up(world, FakeFetcher({"https://a.example/00": [DOWN]}, default=ok(b"other")))
    assert report.needed == pages and report.temporary_percent == pytest.approx(percent)
    assert report.stop_rule is stops
    assert any("5%" in warning for warning in report.warnings) is stops
    assert report.failed_sites == {}


def test_a_whole_site_that_failed_stops_even_under_five_percent(world):
    for number in range(60):
        world.add(f"https://a.example/{number:02d}", content=page_bytes((f"text {number}",), title=f"T{number}"))
    for number in range(3):
        world.add(f"https://b.example/{number}", content=page_bytes((f"other {number}",), title=f"B{number}"))
    report = _give_up(world, FakeFetcher({f"https://b.example/{n}": [DOWN] for n in range(3)}))
    assert report.temporary_percent < 5 and report.stop_rule
    assert list(report.failed_sites) == ["b.example"]
    assert any("b.example" in warning for warning in report.warnings)


# ---------------------------------------------------------------------------------------- state and report
def test_the_state_goes_to_json_and_back_and_the_base_does_not_shrink(world):
    world.add("https://a.example/slow")
    world.add("https://a.example/fine", content=NEW)
    fetcher = FakeFetcher({"https://a.example/slow": [DOWN]}, default=ok(NEW))
    state, _ = world.run(fetcher, apply=True)
    assert len(pages_needing_refetch(world.db, world.storage)) == 1, "the restored page no longer needs one"

    restored = RefetchState.from_json(state.to_json())
    _, report = world.run(fetcher, apply=True, state=restored, at=NOW + HOUR)
    assert report.needed == 2, "the percentage is of the pages that needed a re-fetch, not of what is left"
    assert report.pending[0].attempts == 2


def test_a_state_from_a_dry_run_cannot_be_used_to_apply(world):
    world.add("https://a.example/p")
    state, _ = world.run(FakeFetcher())
    with pytest.raises(ValueError, match="dry run"):
        world.run(FakeFetcher(), apply=True, state=state)


def test_the_original_url_is_asked_and_a_404_on_the_canonical_url_is_pointed_out(world):
    world.add("https://a.example/known")
    world.add("https://a.example/unknown", content=NEW)
    fetcher = FakeFetcher(default=GONE)
    _, report = world.run(fetcher, original_urls={"https://a.example/known": "https://a.example/known/"})
    assert fetcher.asked == ["https://a.example/known/", "https://a.example/unknown"]
    assert [p.asked_original for p in report.permanent] == [True, False]
    assert any("canonical" in warning and "1" in warning for warning in report.warnings)


def test_a_redirect_to_another_page_is_listed(world):
    world.add("https://a.example/article")
    _, report = world.run(FakeFetcher(default=ok(NEW, final="https://a.example/")))
    assert [(p.url, p.final_url) for p in report.redirected] == [("https://a.example/article", "https://a.example/")]


def test_a_fetcher_that_raises_does_not_stop_the_job(world):
    world.add("https://a.example/boom")
    world.add("https://a.example/fine", content=NEW)

    def boom(url):
        raise RuntimeError("unexpected")

    _, report = world.run(FakeFetcher({"https://a.example/boom": [boom]}, default=ok(NEW)), apply=True)
    assert urls(report.undecided) == ["https://a.example/boom"] and urls(report.same) == ["https://a.example/fine"]
    assert "unexpected" in report.undecided[0].reason


def test_nothing_to_do_is_complete_and_starts_no_crawl_run(world):
    _, report = world.run(FakeFetcher(), apply=True)
    assert (report.needed, report.temporary_percent, report.complete, report.stop_rule) == (0, 0, True, False)
    assert world.one("SELECT count(*) FROM knowledge.crawl_runs") == 0


# --------------------------------------------------------------------------------- a URL that was removed
REMOVED = "https://a.example/staff/someone"


def _denying_fetcher(*denied):
    """The real fetcher with a deny-list of removed URLs. Nothing may be requested."""
    def handler(request):
        raise AssertionError("a request was sent")

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    return HttpFetcher(FetchConfig(min_interval=0.0, retries=0), client=client, url_denied=set(denied).__contains__)


def _old_state(dry_run):
    """A state written before the URL was removed: it still holds it."""
    page = Page(REMOVED, "a.example", "0" * 64, "unknown", "unknown", "visible", "document-1", "source-1", ("technology/ai",))
    return RefetchState(dry_run, [PageState(page)])


def test_a_removed_url_is_not_in_the_report_or_the_state(world_free_run):
    state, report = world_free_run(_old_state(True), original_urls={REMOVED: REMOVED + "/"}, denied=REMOVED + "/")
    assert [(p.result, p.reason) for p in report.undecided] == [("undecided", "the URL is on the deny-list")]
    assert "someone" not in repr(report)
    assert "someone" not in state.to_json()
    assert RefetchState.from_json(state.to_json()).pages[0].result == "undecided", "it is settled: never asked again"


def test_a_removed_url_is_not_sent_to_the_crawl_run_error(world_free_run, monkeypatch):
    errors = []
    monkeypatch.setattr("skillforge_data.refetch.start_crawl_run", lambda *a, **kw: "run-1")
    monkeypatch.setattr("skillforge_data.refetch.bump_crawl_run", lambda conn, run, counter, error=None: errors.append((counter, error)))
    monkeypatch.setattr("skillforge_data.refetch.finish_crawl_run", lambda *a, **kw: None)

    world_free_run(_old_state(False), denied=REMOVED, apply=True)

    assert [counter for counter, _ in errors] == ["pages_blocked"]
    assert "deny-list" in errors[0][1] and "someone" not in errors[0][1]


@pytest.fixture
def world_free_run():
    """One round from a given state, without a database: the pages come from the state."""
    def run(state, *, denied, apply=False, **kw):
        return run_refetch(None, MemoryStorage() if apply else None, _denying_fetcher(denied), now=NOW, state=state,
                           dry_run=not apply, config=FetchConfig(), pipeline_version="p1",
                           on_changed=(lambda page: None) if apply else None, **kw)

    return run


def test_a_removed_url_is_not_stored_in_crawl_runs(world):
    world.add(REMOVED)
    _, report = world.run(_denying_fetcher(REMOVED), apply=True)
    assert len(report.undecided) == 1 and "someone" not in repr(report)
    assert world.db.execute("SELECT pages_blocked, error FROM knowledge.crawl_runs").fetchall() == [
        (1, "(removed URL): the URL is on the deny-list")]


# ------------------------------------------------------- the rules for a site (AI, 5 and 7 December), no database
def refused(status):
    """The site answered 401 or 403 for its robots.txt."""
    return lambda url: FetchResult(url=url, outcome="blocked", cause="robots_refused", cause_detail=str(status),
                                   error=f"robots.txt refused (401/403): {url}")


FORBIDDEN = failed("robots_disallowed", outcome="blocked")      # a rule forbids this page, not the whole site
MANY_OK = {"fill.example": [ok()] * 60}                      # keeps the temporary failures of a small site under 5%


def run_sites(layout, rounds=3):
    """`layout` maps a host to the answer of each of its pages. Three rounds, one hour apart, from a state: no database."""
    pages, answers = [], {}
    for host, items in layout.items():
        for number, answer in enumerate(items):
            url = f"https://{host}/{number}"
            pages.append(PageState(Page(url, host, "0" * 64, "unknown", "unknown", "visible", f"d-{url}", f"s-{url}", ("technology/ai",))))
            answers[url] = [answer]
    state = RefetchState(True, pages)
    for round_ in range(rounds):
        state, report = run_refetch(None, None, FakeFetcher(answers), now=NOW + round_ * HOUR, state=state,
                                    config=FetchConfig(), pipeline_version="p1")
    return report


@pytest.mark.parametrize(("robots", "kind"), [(401, "permanent"), (403, "permanent"), (429, "temporary"), (503, "temporary"),
                                              (httpx.ReadTimeout, "temporary")], ids=["401", "403", "429", "503", "timeout"])
def test_the_answer_for_robots_txt_with_the_real_fetcher(robots, kind):
    def handler(request):
        if request.url.path != "/robots.txt":
            raise AssertionError("the page is never requested")
        if robots is httpx.ReadTimeout:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(robots)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    fetcher = HttpFetcher(FetchConfig(min_interval=0.0, retries=0), client=client)
    assert classify(fetcher.fetch("https://a.example/p")) == kind


@pytest.mark.parametrize("status", [401, 403])
def test_a_site_that_refuses_its_robots_txt_is_removed_with_the_reason_and_does_not_stop(status):
    report = run_sites({"no.example": [refused(status)] * 3, **MANY_OK})
    assert len(report.permanent) == 3 and report.held == []
    assert list(report.removed_sites) == ["no.example"] and str(status) in report.removed_sites["no.example"]
    assert not report.stop_rule and report.failed_sites == {}
    assert any("no.example" in warning and "robots.txt" in warning for warning in report.warnings)


def test_three_pages_that_all_fail_temporarily_stop_the_swap():
    report = run_sites({"down.example": [DOWN] * 3, **MANY_OK})
    assert report.temporary_percent < 5 and report.stop_rule
    assert list(report.failed_sites) == ["down.example"] and "temporar" in report.failed_sites["down.example"]


@pytest.mark.parametrize(
    ("answers", "says"),
    [([GONE, GONE, failed("http_status", 410)], "404/410"),
     ([failed("http_status", 401), failed("http_status", 403), failed("http_status", 403)], "401/403")],
    ids=["all gone", "all refused"],
)
def test_three_pages_all_gone_or_all_refused_stop_the_swap_and_nothing_is_removed(answers, says):
    report = run_sites({"moved.example": answers, "other.example": [GONE, ok()]})
    assert report.stop_rule and says in report.failed_sites["moved.example"]
    assert sorted(p.page.host for p in report.held) == ["moved.example"] * 3
    assert [p.page.host for p in report.permanent] == ["other.example"], "only the held site is kept back"


def test_a_host_with_fewer_than_three_pages_follows_the_page_rules():
    report = run_sites({"two.example": [GONE, GONE], "one.example": [failed("http_status", 403)], "slow.example": [DOWN], **MANY_OK})
    assert not report.stop_rule and report.failed_sites == {} and report.held == []
    assert len(report.permanent) == 3 and len(report.temporary) == 1


@pytest.mark.parametrize(
    "answers",
    [[GONE, GONE, DOWN], [GONE, failed("http_status", 403), GONE], [GONE, GONE, ok()], [DOWN, DOWN, failed("http_status", 451)]],
    ids=["gone and temporary", "gone and refused", "one works", "temporary and undecided"],
)
def test_a_mixed_host_does_not_stop_the_swap(answers):
    report = run_sites({"mixed.example": answers, **MANY_OK})
    assert not report.stop_rule and report.failed_sites == {} and report.held == []


def test_pages_removed_for_robots_leave_the_count_of_a_site():
    report = run_sites({"part.example": [FORBIDDEN, FORBIDDEN, GONE, GONE], **MANY_OK})
    assert not report.stop_rule, "two pages are left, under the limit of three"
    assert len(report.permanent) == 4

    report = run_sites({"part.example": [FORBIDDEN, GONE, GONE, GONE], **MANY_OK})
    assert report.stop_rule and len(report.held) == 3 and [p.reason for p in report.permanent] == ["robots_disallowed None"]


def test_pages_removed_for_robots_leave_the_base_of_the_percentage():
    report = run_sites({"a.example": [DOWN] + [ok()] * 18, "no.example": [refused(403)]})
    assert report.needed == 20 and report.temporary_percent == pytest.approx(100 / 19) and report.stop_rule
    assert report.open_cases == [], "decided: they are not in the base (AI)"


def test_a_site_the_rules_do_not_cover_is_listed_open_and_not_guessed():
    report = run_sites({"legal.example": [failed("http_status", 451)] * 3, **MANY_OK})
    assert not report.stop_rule and report.held == [] and report.permanent == []
    assert any("legal.example" in case for case in report.open_cases)
    assert any(warning.startswith("open:") for warning in report.warnings)


def test_a_site_that_refused_after_some_pages_worked_is_listed_open():
    report = run_sites({"late.example": [ok(), refused(401)], **MANY_OK})
    assert any("late.example" in case and "worked" in case for case in report.open_cases)


def test_a_refusal_after_a_redirect_names_the_site_that_refused():
    def moved(url):
        return FetchResult(url=url, outcome="blocked", cause="robots_refused", cause_detail="403",
                           redirects=["https://new.example/p"], error="robots.txt refused (401/403)")

    report = run_sites({"old.example": [moved], **MANY_OK})
    assert list(report.removed_sites) == ["new.example"] and len(report.permanent) == 1


def run_with_rules(rules, *paths):
    """One round with the real fetcher: no.example serves `rules` as its robots.txt, and no page may be requested."""
    def handler(request):
        if request.url.path != "/robots.txt":
            raise AssertionError("a disallowed page was requested")
        return httpx.Response(200, text=rules)

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    pages = [PageState(Page(f"https://no.example{path}", "no.example", "0" * 64, "unknown", "unknown", "visible", f"d-{path}",
                            f"s-{path}", ("technology/ai",))) for path in paths]
    _, report = run_refetch(None, None, HttpFetcher(FetchConfig(min_interval=0.0), client=client), now=NOW,
                            state=RefetchState(True, pages), config=FetchConfig(), pipeline_version="p1")
    return report


def test_a_disallowed_page_is_removed_with_the_reason_and_says_nothing_about_the_site():
    report = run_with_rules("User-agent: *\nDisallow: /private\n", "/private/1", "/private/2", "/private/3")
    assert len(report.permanent) == 3 and all("disallowed by robots.txt" in p.reason for p in report.permanent)
    assert report.removed_sites == {}, "only these paths are disallowed, not the site"
    assert not report.stop_rule and report.held == []


def test_a_site_that_disallows_everything_is_removed_and_recorded_even_with_one_page():
    report = run_with_rules("User-agent: *\nDisallow: /\n", "/guide")
    assert len(report.permanent) == 1 and not report.stop_rule
    assert list(report.removed_sites) == ["no.example"] and "whole site" in report.removed_sites["no.example"]
