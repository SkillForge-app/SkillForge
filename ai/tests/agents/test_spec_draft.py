"""The relaxed response schema (FALLBACK for a provider 400 on the full SkillSpec schema).

The draft asks the model for the same structure with no value constraints; validate_spec
still enforces all of them, and a broken one is repaired through the Architect's loop.
"""

import json
from typing import Any

from litellm.utils import type_to_response_format_param
from pydantic import BaseModel

from core.agents import build_spec
from core.agents.architect import GENERATE, REPAIR, RESPONSE_MODEL, enforce
from core.agents.spec_draft import SkillSpecDraft
from core.analysis import RequestAnalysis
from core.llm import use_fake
from core.spec import SkillSpec, validate_spec
from tests.agents.helpers import ScriptedGateway, good_spec, screened

CONSTRAINTS = (
    "pattern",
    "format",
    "const",
    "default",
    "minItems",
    "maxItems",
    "minLength",
    "maxLength",
    "uniqueItems",
    "minimum",
    "maximum",
)


def keywords(node: Any, found: set[str]) -> set[str]:
    """The JSON-schema keywords used anywhere (property and definition names are not keywords)."""
    if isinstance(node, dict):
        for key, value in node.items():
            found.add(key)
            if key in ("properties", "$defs") and isinstance(value, dict):
                for named in value.values():
                    keywords(named, found)
            else:
                keywords(value, found)
    elif isinstance(node, list):
        for item in node:
            keywords(item, found)
    return found


def schema(model: type[BaseModel]) -> dict[str, Any]:
    result: dict[str, Any] = type_to_response_format_param(model)  # what LiteLLM sends
    return result


def test_the_architect_asks_for_the_draft() -> None:
    assert RESPONSE_MODEL is SkillSpecDraft


def test_the_draft_schema_has_no_value_constraints() -> None:
    found = keywords(schema(SkillSpecDraft), set())
    assert not found & set(CONSTRAINTS)
    # and only keywords the live analyzer schema (RequestAnalysis) already sends
    live = keywords(schema(RequestAnalysis), set())
    assert found - {"description", "title"} <= live | {"properties", "$defs"}


def fields(model: type[BaseModel]) -> dict[str, Any]:
    """The field tree of a model: names, required or not, nested models by their fields."""
    out: dict[str, Any] = {}
    for name, info in model.model_fields.items():
        nested = [
            a for a in _leaves(info.annotation) if isinstance(a, type) and issubclass(a, BaseModel)
        ]
        out[name] = (info.is_required(), [fields(m) for m in nested])
    return out


def _leaves(annotation: Any) -> list[Any]:
    from typing import get_args

    args = get_args(annotation)
    return [annotation] if not args else [x for a in args for x in _leaves(a)]


def test_the_draft_has_the_same_structure_as_skillspec() -> None:
    assert fields(SkillSpecDraft) == fields(SkillSpec)


def test_a_valid_draft_gives_exactly_the_strict_spec() -> None:
    data = good_spec()
    via_draft = SkillSpecDraft.model_validate_json(json.dumps(data)).model_dump(mode="json")
    result = validate_spec(via_draft)
    assert result.ok and result.spec == SkillSpec.model_validate_json(json.dumps(data))
    analyzed = screened()
    assert (
        validate_spec(enforce(analyzed, via_draft)).spec
        == validate_spec(enforce(analyzed, data)).spec
    )


def test_unknown_fields_are_still_refused_by_the_draft() -> None:
    data = {**good_spec(), "invented": 1}
    try:
        SkillSpecDraft.model_validate_json(json.dumps(data))
    except ValueError:
        return
    raise AssertionError("an unknown field passed the draft")


async def test_a_broken_constraint_is_repaired_by_the_architect_loop() -> None:
    """A 600-character step passes the draft schema (so the gateway accepts the reply), fails
    validate_spec with a coded issue, and the repair prompt fixes it on attempt 2."""
    long_step = good_spec()
    long_step["procedures"][0]["steps"][0] = "x" * 600
    gateway = ScriptedGateway({GENERATE: [long_step], REPAIR: [good_spec()]})
    with use_fake(gateway):  # type: ignore[arg-type]
        result = await build_spec(screened())
    assert result.ok and result.attempts == 2
    assert gateway.prompts() == [GENERATE, REPAIR]
    issues = gateway.calls[1][1]["issues"]
    assert any("/procedures/0/steps/0" in i and "schema.string_too_long" in i for i in issues)
