"""Reference files on the live design path: RealPipeline.design runs the reference writer (AI-13)
after the Architect and returns one file per reference, dropping a reference that got none.

Offline: the fake retriever (fixture passages), the canned Architect and writer replies
(tests/fixtures/llm/) or scripted ones. No network, no model.
"""

from collections.abc import Iterator

import pytest

from core.agents import ArchitectResult, build_spec
from core.agents.writers import ReferenceFile, WriterRefused, write_references
from core.agents.writers.references import PROMPT
from core.knowledge import FakeRetriever, set_retriever
from core.llm import FakeGateway, LLMUnavailable, skill_run, use_fake
from core.pipeline import FakePipeline, ProgressEvent, RealPipeline, example_reference_files
from core.pipeline import references as pipeline_references
from core.pipeline.interface import DESIGN_PAUSED_MESSAGE, DESIGN_READY_MESSAGE
from core.pipeline.references import REFERENCE_DROPPED, drop_references
from core.spec import Issue, SkillSpec, validate_spec
from tests.agents.helpers import screened


@pytest.fixture(autouse=True)
def passages() -> Iterator[FakeRetriever]:
    retriever = FakeRetriever()
    previous = set_retriever(retriever)
    yield retriever
    set_retriever(previous)


def files_of(spec: SkillSpec) -> set[str]:
    return {r.file for r in spec.knowledge.references}


async def test_design_returns_a_file_for_every_reference(fake: FakeGateway) -> None:
    result = await RealPipeline().design(screened("ai-engineer"))
    assert result.status == "ok" and result.value is not None
    spec = result.value
    assert spec.knowledge.references and set(result.reference_files) == files_of(spec)
    for ref in spec.knowledge.references:
        markdown = result.reference_files[ref.file]
        assert markdown.startswith("# ") and "## Sources" in markdown and "<https://" in markdown
    assert not any(i.code == REFERENCE_DROPPED for i in result.issues)
    writer_calls = [c for c in fake.calls if c.prompt_id == PROMPT]
    refs = len(spec.knowledge.references)
    assert refs <= len(writer_calls) <= 2 * refs  # one write, at most one repair, per file
    assert result.usage.calls == len(fake.calls)  # the writer's calls are in the step's usage


async def test_a_reference_without_a_file_is_dropped_with_its_uses_and_sources(
    fake: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_writer = write_references

    async def first_file_empty(*args: object, **kwargs: object) -> list[ReferenceFile]:
        files = await real_writer(*args, **kwargs)  # type: ignore[arg-type]
        empty = ReferenceFile(
            files[0].reference_id,
            files[0].path,
            files[0].title,
            "",
            (),
            issues=(Issue("", "llm_output_invalid", "bad reply"),),
        )
        return [empty, *files[1:]]

    monkeypatch.setattr(pipeline_references, "write_references", first_file_empty)
    architect = await build_spec(screened("ai-engineer"))
    assert architect.spec is not None
    dropped = architect.spec.knowledge.references[0]

    result = await RealPipeline().design(screened("ai-engineer"))
    assert result.status == "ok" and result.value is not None
    spec = result.value
    assert dropped.id not in {r.id for r in spec.knowledge.references}
    assert (
        set(result.reference_files) == files_of(spec) and dropped.file not in result.reference_files
    )
    assert all(dropped.id not in p.uses for p in spec.procedures)
    cited = {s for r in spec.knowledge.references for s in r.sources}
    assert {s.id for s in spec.sources} == cited
    [issue] = [i for i in result.issues if i.code == REFERENCE_DROPPED]
    assert issue.severity == "warning" and "llm_output_invalid" in issue.message
    assert validate_spec(spec.model_dump(mode="json")).ok


async def test_a_refusing_writer_drops_every_reference(
    fake: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refuse(*args: object, **kwargs: object) -> list[ReferenceFile]:
        raise WriterRefused("no")

    monkeypatch.setattr(pipeline_references, "write_references", refuse)
    result = await RealPipeline().design(screened("ai-engineer"))
    assert result.status == "ok" and result.value is not None
    assert result.value.knowledge.references == [] and result.value.sources == []
    assert all(p.uses == [] for p in result.value.procedures)
    assert result.reference_files == {}
    assert {i.code for i in result.issues} >= {REFERENCE_DROPPED}


async def test_writer_provider_down_means_retry_later_with_one_closing_event(
    fake: FakeGateway,
) -> None:
    fake.register_error(PROMPT, LLMUnavailable("down"))
    events: list[ProgressEvent] = []
    result = await RealPipeline().design(screened("ai-engineer"), on_progress=events.append)
    assert (result.status, result.error_code) == ("retry_later", "provider_unavailable")
    assert result.value is None and result.reference_files == {}
    closing = [e for e in events if e.stage in ("done", "failed")]
    assert [(e.stage, e.message) for e in closing] == [("failed", DESIGN_PAUSED_MESSAGE)]


async def test_an_ok_design_closes_once_after_the_files(fake: FakeGateway) -> None:
    events: list[ProgressEvent] = []
    result = await RealPipeline().design(screened("ai-engineer"), on_progress=events.append)
    assert result.status == "ok"
    closing = [e for e in events if e.stage in ("done", "failed")]
    assert [(e.stage, e.message) for e in closing] == [("done", DESIGN_READY_MESSAGE)]
    assert events[-1] == closing[0]


async def test_the_writer_counts_against_the_skill_budget() -> None:
    """Each fake call costs $0.10: the Architect's one call uses up a $0.10 budget, so the
    writer's first call is refused. The budget covers the whole design step."""
    with use_fake(FakeGateway(cost_usd=0.10)) as gateway, skill_run("s-1", budget_usd=0.10):
        result = await RealPipeline().design(screened("ai-engineer"))
    assert (result.status, result.error_code) == ("failed", "budget_exceeded")
    assert result.reference_files == {}
    assert result.usage.calls == 1 and result.usage.cost_usd == pytest.approx(
        0.10
    )  # no writer call paid
    assert any(c.prompt_id == PROMPT for c in gateway.calls)  # the writer tried, and was refused


async def test_without_passages_no_writer_runs(fake: FakeGateway) -> None:
    result = await RealPipeline().design(screened("ai-engineer", domain="design/ux"))
    assert result.status == "ok" and result.value is not None
    assert result.value.knowledge.references == [] and result.reference_files == {}
    assert not [c for c in fake.calls if c.prompt_id == PROMPT]
    assert any(i.code == "knowledge_not_found" for i in result.issues)


async def test_drop_references_keeps_a_valid_spec(fake: FakeGateway) -> None:
    architect: ArchitectResult = await build_spec(screened("ai-engineer"))
    assert architect.spec is not None
    ids = [r.id for r in architect.spec.knowledge.references]
    every = drop_references(architect.spec, ids)
    assert every.knowledge.references == [] and every.sources == []
    none = drop_references(architect.spec, [])
    assert none == architect.spec


async def test_the_fake_design_returns_a_file_for_every_reference() -> None:
    result = await FakePipeline().design(screened("ai-engineer"))
    assert result.status == "ok" and result.value is not None
    assert set(result.reference_files) == files_of(result.value)
    assert result.reference_files == example_reference_files(result.value)
    for markdown in result.reference_files.values():
        assert "no model was called" in markdown and "<https://" in markdown


async def test_a_scripted_fake_failure_has_no_files() -> None:
    fake = FakePipeline()
    fake.set("design", "failed", error_code="invalid_spec")
    result = await fake.design(screened("ai-engineer"))
    assert result.reference_files == {}
