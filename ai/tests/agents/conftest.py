from collections.abc import Iterator

import pytest

from core.knowledge import Passage, set_retriever
from core.llm import FakeGateway, load_config, set_gateway, use_fake
from core.llm.prompts import clear_prompt_cache


@pytest.fixture(autouse=True)
def _fresh_state() -> Iterator[None]:
    clear_prompt_cache()
    load_config.cache_clear()
    yield
    set_gateway(None)


@pytest.fixture
def fake() -> Iterator[FakeGateway]:
    """Real prompt files and the default fixtures in tests/fixtures/llm/."""
    with use_fake(FakeGateway()) as gateway:
        yield gateway


class NoPassages:
    """A knowledge index with nothing for any domain."""

    async def retrieve(self, query: str, domain: str, k: int = 5) -> list[Passage]:
        return []


@pytest.fixture
def no_passages() -> Iterator[None]:
    """The Architect finds no passages, so it designs without web knowledge: with exactly the
    prompts and response schema AI-07's gate measured (architect/generate v3, architect/repair
    v1, SkillSpecResponse). For the tests of the loop, the run rules and the pipeline."""
    previous = set_retriever(NoPassages())
    yield
    set_retriever(previous)
