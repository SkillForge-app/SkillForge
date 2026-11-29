"""The Architect's response schema (AI-07, E13): SkillSpecResponse, the trimmed strict schema.

Providers refuse the full SkillSpec's grammar as too large (E13 pilots, 2026-11-28). The model
is asked for SkillSpecResponse: SkillSpec's structure without value constraints and without
the fields `enforce` fills; validate_spec still enforces the full SkillSpec on every reply.
These tests pin the schema's shape, so it cannot silently grow back over the limit.
"""

import json
from typing import Any, get_args

import pytest
from litellm.utils import type_to_response_format_param
from pydantic import BaseModel, ValidationError

from core.agents import build_spec
from core.agents.architect import CITED_RESPONSE_MODEL, GENERATE, REPAIR, RESPONSE_MODEL, enforce
from core.agents.spec_draft import (
    NOT_ASKED,
    NOT_ASKED_SKILL,
    SkillSpecCitedResponse,
    SkillSpecDraft,
    SkillSpecResponse,
    as_cited_response,
    as_response,
    nest_references,
)
from core.analysis import RequestAnalysis
from core.llm import use_fake
from core.pipeline import example_spec
from core.spec import SkillSpec, validate_spec
from tests.agents.helpers import ScriptedGateway, full_cited_spec, good_spec, screened

# SkillSpecResponse is the no-knowledge path: the Architect's loop runs here without passages.
pytestmark = pytest.mark.usefixtures("no_passages")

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
# The shape that was accepted live (probe of 2026-11-29, E13): every host had refused the draft
# (12 objects, 49 properties, 19 arrays) and SkillSpec (the same). Growing it needs a new probe.
ACCEPTED_SHAPE = {"objects": 9, "properties": 33, "arrays": 15}
# AI-12's cited response: SkillSpecResponse plus one flat `references` list. Between the accepted
# shape and the refused one, so it is accepted only once a live call has used it (the AI-12 dev
# pilot); until then this pins it so it cannot grow unnoticed.
CITED_SHAPE = {"objects": 10, "properties": 37, "arrays": 17}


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


def shape(model: type[BaseModel]) -> dict[str, int]:
    """Objects, properties and arrays in the schema LiteLLM sends for `model`."""
    root = schema(model)["json_schema"]["schema"]
    nodes: list[Any] = [root, *root.get("$defs", {}).values()]
    out = {"objects": 0, "properties": 0, "arrays": 0}
    while nodes:
        node = nodes.pop()
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                out["objects"] += 1
                out["properties"] += len(node["properties"])
            out["arrays"] += node.get("type") == "array"
            nodes += [v for k, v in node.items() if k != "$defs"]
        elif isinstance(node, list):
            nodes += node
    return out


def test_the_architect_asks_for_the_trimmed_response() -> None:
    assert RESPONSE_MODEL is SkillSpecResponse
    assert schema(SkillSpecResponse)["json_schema"]["strict"] is True


def test_the_response_schema_keeps_the_shape_that_was_accepted() -> None:
    assert shape(SkillSpecResponse) == ACCEPTED_SHAPE
    assert shape(SkillSpecDraft) == {"objects": 12, "properties": 49, "arrays": 19}  # refused


def test_the_response_schema_has_no_value_constraints() -> None:
    found = keywords(schema(SkillSpecResponse), set())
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
    args = get_args(annotation)
    return [annotation] if not args else [x for a in args for x in _leaves(a)]


def test_the_draft_has_the_same_structure_as_skillspec() -> None:
    assert fields(SkillSpecDraft) == fields(SkillSpec)


def test_the_response_leaves_out_exactly_the_fields_enforce_fills() -> None:
    draft, response = fields(SkillSpecDraft), fields(SkillSpecResponse)
    assert set(draft) - set(response) == set(NOT_ASKED)
    skill_draft = draft["skill"][1][0]
    skill_response = response["skill"][1][0]
    assert set(skill_draft) - set(skill_response) == set(NOT_ASKED_SKILL)
    assert {k: v for k, v in draft.items() if k not in NOT_ASKED and k != "skill"} == {
        k: v for k, v in response.items() if k != "skill"
    }
    # enforce gives every left-out field its value; knowledge and sources keep their defaults
    analyzed = screened()
    spec = enforce(analyzed, good_spec())
    assert {"spec_version", "targets"} <= set(spec)
    assert spec["skill"]["kind"] == analyzed.kind and spec["skill"]["domain"] == analyzed.domain
    result = validate_spec(spec)
    assert result.ok and result.spec is not None
    assert result.spec.knowledge.references == [] and result.spec.sources == []


def test_a_valid_reply_gives_exactly_the_strict_spec() -> None:
    """A full v0 spec, sent through the response model and enforce, is the same SkillSpec as
    the full spec through enforce."""
    analyzed = screened()
    full = json.loads(example_spec("ai-engineer").model_dump_json())
    full.update(knowledge={"references": []}, sources=[])  # v0: no web knowledge
    for procedure in full["procedures"]:
        procedure["uses"] = []
    reply = SkillSpecResponse.model_validate_json(json.dumps(as_response(full)))
    via_reply = validate_spec(enforce(analyzed, reply.model_dump(mode="json")))
    direct = validate_spec(enforce(analyzed, full))
    assert via_reply.ok and direct.ok and via_reply.spec == direct.spec


@pytest.mark.parametrize("field", [*NOT_ASKED, "invented"])
def test_fields_outside_the_response_are_refused(field: str) -> None:
    data = {**good_spec(), field: [] if field != "spec_version" else "0.2"}
    with pytest.raises(ValidationError):
        SkillSpecResponse.model_validate_json(json.dumps(data))


async def test_a_broken_constraint_is_repaired_by_the_architect_loop() -> None:
    """A 600-character step passes the response schema (so the gateway accepts the reply),
    fails validate_spec with a coded issue, and the repair prompt fixes it on attempt 2."""
    long_step = good_spec()
    long_step["procedures"][0]["steps"][0] = "x" * 600
    gateway = ScriptedGateway({GENERATE: [long_step], REPAIR: [good_spec()]})
    with use_fake(gateway):  # type: ignore[arg-type]
        result = await build_spec(screened())
    assert result.ok and result.attempts == 2
    assert gateway.prompts() == [GENERATE, REPAIR]
    issues = gateway.calls[1][1]["issues"]
    assert any("/procedures/0/steps/0" in i and "schema.string_too_long" in i for i in issues)


# ---------------------------------------------------------------- the cited response (AI-12)


def test_the_cited_response_adds_only_a_flat_references_list() -> None:
    assert CITED_RESPONSE_MODEL is SkillSpecCitedResponse
    assert schema(SkillSpecCitedResponse)["json_schema"]["strict"] is True
    assert shape(SkillSpecCitedResponse) == CITED_SHAPE
    cited, plain = fields(SkillSpecCitedResponse), fields(SkillSpecResponse)
    assert set(cited) - set(plain) == {"references"}
    assert {k: v for k, v in cited.items() if k != "references"} == plain
    [reference] = cited["references"][1]
    assert reference == {"id": (True, []), "title": (True, []), "sources": (True, [])}
    found = keywords(schema(SkillSpecCitedResponse), set())
    assert not found & set(CONSTRAINTS)


def test_a_cited_reply_gives_exactly_the_cited_spec() -> None:
    """A full cited spec, sent through the cited response and nest_references, has the same
    references (with their files) as the full spec."""
    full = full_cited_spec()
    reply = SkillSpecCitedResponse.model_validate_json(json.dumps(as_cited_response(full)))
    nested = nest_references(reply.model_dump(mode="json"))
    assert nested["knowledge"]["references"] == full["knowledge"]["references"]
    assert nest_references(nested) == nested  # idempotent
    assert "references" not in nested


@pytest.mark.parametrize("field", ["knowledge", "sources", "spec_version", "targets"])
def test_the_cited_response_still_refuses_what_enforce_fills(field: str) -> None:
    data = {**as_cited_response(full_cited_spec()), field: [] if field != "spec_version" else "0.2"}
    with pytest.raises(ValidationError):
        SkillSpecCitedResponse.model_validate_json(json.dumps(data))
