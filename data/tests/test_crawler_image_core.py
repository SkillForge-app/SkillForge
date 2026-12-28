"""OPS-09 (#131): the crawler image has a `core.knowledge` with `normalise_url` and nothing else (and no `core.llm`).

The three commands that run in that image must work with it: `python -m skillforge_data.crawler`, the re-fetch job (`run_refetch`), and
`python -m skillforge_data.takedown` (what `remove-url.sh` runs). The tests put a fake `core.knowledge` in place of AI's: it has only
`normalise_url`, and **any other name asked of it, and any import of another `core` module, is recorded**. Nothing here needs a database.
"""
import importlib.abc
import sys
import types

import pytest
from fakes import fake_normalise_url
from test_denylist_wiring import CONFIG, NOW, OK, REMOVED, Web, remove

from skillforge_data import daily, takedown
from skillforge_data.crawler import cli
from skillforge_data.refetch import Page, PageState, RefetchState, run_refetch


class ImageKnowledge(types.ModuleType):
    """`core.knowledge` of the crawler image: `normalise_url`, and an AttributeError (recorded) for every other name."""

    def __init__(self):
        super().__init__("core.knowledge")
        self.normalise_url = fake_normalise_url
        self.asked_for = []

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        self.asked_for.append(name)
        raise AttributeError(f"the crawler image's core.knowledge has no {name}")


class OtherCoreModules(importlib.abc.MetaPathFinder):
    """Records, and refuses, any import of a `core.*` module other than `core.knowledge` (the image has no `core.llm`)."""

    def __init__(self):
        self.imported = []

    def find_spec(self, fullname, path=None, target=None):
        if fullname == "core" or (fullname.startswith("core.") and fullname != "core.knowledge"):
            self.imported.append(fullname)
            raise ImportError(f"the crawler image has no {fullname}")


@pytest.fixture
def image(monkeypatch):
    knowledge = ImageKnowledge()
    finder = OtherCoreModules()
    core = types.ModuleType("core")
    core.__path__ = []
    core.knowledge = knowledge
    for name in [n for n in sys.modules if n == "core" or n.startswith("core.")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "core", core)
    monkeypatch.setitem(sys.modules, "core.knowledge", knowledge)
    monkeypatch.setattr(sys, "meta_path", [finder, *sys.meta_path])
    return types.SimpleNamespace(knowledge=knowledge, finder=finder)


def nothing_else_was_used(image):
    assert image.knowledge.asked_for == [], f"asked core.knowledge for {image.knowledge.asked_for}"
    assert image.finder.imported == [], f"imported {image.finder.imported}"


# ---------------------------------------------------------------------------------------------------------------- the crawl command
@pytest.fixture
def writes(monkeypatch):
    """The crawler's writes, replaced: what the image gives is the point here, not the database."""
    monkeypatch.setattr("skillforge_data.crawler.run.start_crawl_run", lambda *a, **kw: "run-1")
    monkeypatch.setattr("skillforge_data.crawler.run.bump_crawl_run", lambda *a, **kw: None)
    monkeypatch.setattr("skillforge_data.crawler.run.finish_crawl_run", lambda *a, **kw: None)
    monkeypatch.setattr("skillforge_data.crawler.run.upsert_source", lambda *a, **kw: "source-1")


class FakeConnection:
    def execute(self, *args, **kw):
        return self

    def fetchone(self):
        return ("unknown", "unknown")


def test_the_crawl_command_runs_with_only_normalise_url_and_a_removed_page_is_still_refused(image, writes, tmp_path, empty_deny_list):
    remove(empty_deny_list)                           # a list that is not empty makes the command ask the image for normalise_url
    urls = tmp_path / "urls.txt"
    urls.write_text(f"{OK}\n{REMOVED}\n", encoding="utf-8")
    web = Web()
    code = cli.main(["--urls", str(urls), "--domain", "technology/ai", "--pipeline-version", "p1"], conn=FakeConnection(), fetcher=web.fetcher)
    assert code == 0
    assert web.pages() == [OK], "the removed page was compared with the list through the image's normalise_url"
    nothing_else_was_used(image)


# ----------------------------------------------------------------------------------------------------------------------- the re-fetch
def test_the_re_fetch_job_runs_with_only_normalise_url_and_a_removed_page_is_not_asked(image, empty_deny_list):
    remove(empty_deny_list)

    class Asked:
        def __init__(self):
            self.asked = []

        def fetch(self, url, *a, **kw):
            self.asked.append(url)
            raise AssertionError("nothing may be fetched")

    state = RefetchState(True, [PageState(Page(REMOVED, "people.example.org", "0" * 64, "unknown", "unknown", "visible", "d0", "s0",
                                              ("technology/ai",)))])
    fetcher = Asked()
    run_refetch(None, None, fetcher, now=NOW, state=state, pipeline_version="p1", config=CONFIG)      # no normalise_url given: the image's
    assert fetcher.asked == []
    nothing_else_was_used(image)


# --------------------------------------------------------------------------------------------------------------------- the takedown
def test_the_takedown_command_runs_with_only_normalise_url_and_keeps_the_flags_of_remove_url_sh(image, monkeypatch, tmp_path, capsys):
    """`remove-url.sh` runs: python -m skillforge_data.takedown --deny-list FILE --audit FILE [URL] [--apply] [--accept-copies]."""
    seen = {}

    def fake_remove_url(conn, url, **kw):
        seen.update(kw, url=url)
        seen["canonical"] = kw["normalise_url"](url)               # what the real command does with it
        return takedown.RemovalReport(applied=kw["apply"], found=False, url_sha256="0" * 64)

    monkeypatch.setattr(takedown, "remove_url", fake_remove_url)
    deny, audit = tmp_path / "deny-list.txt", tmp_path / "audit.log"
    code = takedown.main([REMOVED, "--deny-list", str(deny), "--audit", str(audit), "--apply", "--accept-copies"], conn=object())
    assert code == 0
    assert (seen["url"], seen["deny_list_path"], seen["audit_path"], seen["apply"], seen["accept_copies"]) == (
        REMOVED, str(deny), str(audit), True, True)
    assert seen["canonical"] == fake_normalise_url(REMOVED), "the normalise_url of the command is the one of the image"
    nothing_else_was_used(image)


def test_the_flags_remove_url_sh_passes_are_the_ones_the_takedown_command_has():
    parser_help = _help_of(takedown.main)
    for flag in ("--deny-list", "--audit", "--apply", "--accept-copies"):
        assert flag in parser_help, f"remove-url.sh passes {flag}"


def _help_of(main):
    import contextlib
    import io

    out = io.StringIO()
    with contextlib.redirect_stdout(out), pytest.raises(SystemExit):
        main(["--help"])
    return out.getvalue()


def test_the_flags_schedule_py_passes_to_the_daily_command_are_still_there():
    """`schedule.py` runs `python -m skillforge_data.daily --retention [--apply]` and `--checks`."""
    help_text = _help_of(daily.main)
    for flag in ("--retention", "--checks", "--apply"):
        assert flag in help_text, f"schedule.py passes {flag}"
