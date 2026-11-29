import json
from collections.abc import Mapping, Sequence
from typing import Any, TypeVar

from pydantic import BaseModel

from core.agents.spec_draft import as_response
from core.analysis import AnalyzedRequest
from core.llm import load_prompt
from core.pipeline import example_request, example_spec

T = TypeVar("T", bound=BaseModel)


def good_spec() -> dict[str, Any]:
    """A valid model reply (SkillSpecResponse) built from the ai-engineer example: without the
    fields `enforce` fills, and as v0 has no knowledge, no procedure `uses` a reference."""
    data = as_response(json.loads(example_spec("ai-engineer").model_dump_json()))
    for procedure in data["procedures"]:
        procedure["uses"] = []
    return data


def bad_spec() -> dict[str, Any]:
    """Valid per field, but a procedure produces an output that does not exist (cross-field)."""
    data = good_spec()
    data["procedures"][0]["produces"].append("out-missing")
    return data


def screened(name: str = "ai-engineer", **changes: Any) -> AnalyzedRequest:
    data = json.loads(example_request(name).model_dump_json())
    data.update(changes)
    return AnalyzedRequest.model_validate_json(json.dumps(data))


class ScriptedGateway:
    """Returns the next scripted output (or raises it) per prompt id; records every call."""

    def __init__(self, script: Mapping[str, Sequence[Any]]) -> None:
        self.script = {k: list(v) for k, v in script.items()}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def complete(
        self,
        prompt_id: str,
        inputs: Mapping[str, Any],
        output_model: type[T],
        *,
        model_role: str | None = None,
    ) -> T:
        load_prompt(prompt_id).render(inputs)  # the real prompt must accept the inputs
        self.calls.append((prompt_id, dict(inputs)))
        item = self.script[prompt_id].pop(0)
        if isinstance(item, Exception):
            raise item
        return output_model.model_validate_json(json.dumps(item))

    async def embed(
        self, texts: Sequence[str], *, model_role: str = "embedding"
    ) -> list[list[float]]:
        raise NotImplementedError

    def prompts(self) -> list[str]:
        return [p for p, _ in self.calls]
