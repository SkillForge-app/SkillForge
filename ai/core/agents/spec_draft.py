"""The response schema the Skill Architect asks the model for (AI-07): SkillSpecResponse.

Why not the full SkillSpec: a strict `response_format` is compiled into a grammar by the
provider, and the full SkillSpec schema is too large for it. In the E13 dev pilots of
2026-11-28 every host (Google, Anthropic, Azure) refused every call with HTTP 400 "the compiled
grammar is too large", first for SkillSpec and then for SkillSpecDraft. The grammar grows with
the schema's structure (in strict mode every field is required), not only its constraints.

Two steps, both generated from SkillSpec so they cannot drift from it:
- SkillSpecDraft: the same structure, field names, types and enums, with no value constraints
  (no patterns, lengths, item counts, formats, const, defaults or uniqueness).
- SkillSpecResponse: SkillSpecDraft without the fields the model never has to write.
  `enforce` sets spec_version, targets, skill.kind and skill.domain from the analysis, and v0
  leaves knowledge and sources empty (SkillSpec's defaults). This is what is sent: 9 objects,
  33 properties and 15 arrays, accepted live in the probe of 2026-11-29 (E13), where the draft
  (12 objects, 49 properties, 19 arrays) was refused. tests/agents/test_spec_draft.py pins that
  shape so it cannot silently grow back.

With web knowledge (AI-12), the Architect asks for SkillSpecCitedResponse instead: the same
SkillSpecResponse plus one flat top-level list, `references: [{id, title, sources}]`. The model
cites source ids only; `nest_references` (called by `enforce`) moves the list under
knowledge.references and sets each `file` (references/<id>.md), and `enforce` builds `sources[]`
from the retrieved pages, so the model never writes a URL. Flat rather than nested under
`knowledge`, to keep the grammar as small as possible: 10 objects, 37 properties, 17 arrays
(between the accepted 9/33/15 and the refused 12/49/19; accepted live in the AI-12 dev pilot of
2026-11-29, E15, and pinned by tests/agents/test_spec_draft.py). SkillSpecResponse, the shape
AI-07's gate (E13) was measured with, is unchanged and still used when there are no passages.

Nothing is lost: the Architect applies `enforce` and then the full `validate_spec` to every
reply, and every constraint the model breaks comes back through the repair loop as a coded
issue (path, code, message).

Fallback if a host ever refuses SkillSpecResponse too (documented, not built): JSON mode
(`response_format={"type": "json_object"}`, no schema, so no grammar) plus the gateway's
existing one-shot schema repair. Probed on 2026-11-29: accepted (HTTP 200), but its first reply
had one unknown field, so it needs that repair more often than a strict schema.
"""

import types
from collections.abc import Mapping
from datetime import date
from functools import cache
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from pydantic import AnyUrl, BaseModel, ConfigDict, Field, create_model
from pydantic.fields import FieldInfo
from pydantic_core import PydanticUndefined

from core.spec import SkillSpec
from core.spec.models import Reference, SkillMeta

# The fields the model is not asked for (see the module docstring).
NOT_ASKED = ("spec_version", "targets", "knowledge", "sources")
NOT_ASKED_SKILL = ("kind", "domain")


def relax(annotation: Any) -> Any:
    """`annotation` without value constraints (lengths, patterns, formats, const)."""
    origin = get_origin(annotation)
    if origin is Annotated:
        return relax(get_args(annotation)[0])
    if origin is Literal:
        values = get_args(annotation)
        return str if len(values) == 1 else annotation  # a single value is a `const`
    if origin is list:
        return list[relax(get_args(annotation)[0])]  # type: ignore[misc]
    if origin in (Union, types.UnionType):
        return Union[tuple(relax(a) for a in get_args(annotation))]  # noqa: UP007
    if isinstance(annotation, type):
        if issubclass(annotation, BaseModel):
            return draft_model(annotation)
        if issubclass(annotation, (date, AnyUrl)):
            return str  # format: date / uri
    if annotation is not None and "Url" in getattr(annotation, "__name__", ""):
        return str  # pydantic's HttpUrl and friends
    return annotation


def _field(info: FieldInfo) -> Any:
    """The field's description and whether it is required; no constraint, no schema default."""
    if info.default is not PydanticUndefined:
        value = info.default
        return Field(default_factory=lambda: value, description=info.description)
    if info.default_factory is not None:
        return Field(default_factory=info.default_factory, description=info.description)
    return Field(description=info.description)


@cache
def draft_model(model: type[BaseModel]) -> type[BaseModel]:
    """A copy of `model` (and its nested models) without value constraints."""
    fields = {
        name: (relax(info.annotation), _field(info)) for name, info in model.model_fields.items()
    }
    name = "SkillSpecDraft" if model is SkillSpec else f"{model.__name__}Draft"
    created: type[BaseModel] = create_model(  # type: ignore[call-overload]
        name, __config__=ConfigDict(extra="forbid", title=name), **fields
    )
    return created


def _without(
    model: type[BaseModel], drop: tuple[str, ...], name: str, **replace: Any
) -> type[BaseModel]:
    fields: dict[str, Any] = {
        n: (f.annotation, f) for n, f in model.model_fields.items() if n not in drop
    }
    fields.update(replace)
    created: type[BaseModel] = create_model(
        name, __config__=ConfigDict(extra="forbid", title=name), **fields
    )
    return created


SkillSpecDraft = draft_model(SkillSpec)
SkillMetaResponse = _without(draft_model(SkillMeta), NOT_ASKED_SKILL, "SkillMetaResponse")
SkillSpecResponse = _without(
    SkillSpecDraft,
    NOT_ASKED,
    "SkillSpecResponse",
    skill=(SkillMetaResponse, Field(description=SkillSpecDraft.model_fields["skill"].description)),
)


# The cited response (AI-12): each reference as the model writes it. `file` is left out (it is
# always references/<id>.md, set by nest_references) and `title` is required here, so the
# schema has no anyOf/null branch for it.
REFERENCE_FILE = "references/{id}.md"
ReferenceResponse = create_model(
    "ReferenceResponse",
    __config__=ConfigDict(extra="forbid", title="ReferenceResponse"),
    id=(str, Field(description=Reference.model_fields["id"].description)),
    title=(str, Field(description="A short title for the reference file.")),
    sources=(
        list[str],
        Field(description="The source ids (src-1, src-2, ...) of the passages it draws on."),
    ),
)
REFERENCES_DESCRIPTION = (
    "The skill's reference files, one per topic it needs from the passages, each citing the "
    "source ids it draws on."
)


def _cited(response: type[BaseModel]) -> type[BaseModel]:
    """`response` with `references` added after `expertise` (procedures cite them in `uses`)."""
    fields: dict[str, Any] = {}
    for name, info in response.model_fields.items():
        fields[name] = (info.annotation, info)
        if name == "expertise":
            fields["references"] = (
                list[ReferenceResponse],
                Field(description=REFERENCES_DESCRIPTION),
            )
    created: type[BaseModel] = create_model(
        "SkillSpecCitedResponse",
        __config__=ConfigDict(extra="forbid", title="SkillSpecCitedResponse"),
        **fields,
    )
    return created


def as_response(spec: Mapping[str, Any]) -> dict[str, Any]:
    """A spec (e.g. from YAML or a test) as the model answers: without the NOT_ASKED fields."""
    out = {k: v for k, v in spec.items() if k not in NOT_ASKED}
    if isinstance(out.get("skill"), Mapping):
        out["skill"] = {k: v for k, v in out["skill"].items() if k not in NOT_ASKED_SKILL}
    return out


SkillSpecCitedResponse = _cited(SkillSpecResponse)


def nest_references(reply: Mapping[str, Any]) -> dict[str, Any]:
    """A cited reply in SkillSpec form: the top-level `references` moved under
    knowledge.references, each with its file. A reply without the key is returned as it is
    (a copy), so this is idempotent."""
    out = dict(reply)
    if "references" not in out:
        return out
    references = out.pop("references") or []
    nested = []
    for ref in references:
        if isinstance(ref, Mapping):
            ref = {**ref}
            if isinstance(ref.get("id"), str):
                ref.setdefault("file", REFERENCE_FILE.format(id=ref["id"]))
        nested.append(ref)
    knowledge = out.get("knowledge")
    out["knowledge"] = {
        **(knowledge if isinstance(knowledge, Mapping) else {}),
        "references": nested,
    }
    return out


def as_cited_response(spec: Mapping[str, Any]) -> dict[str, Any]:
    """A spec as the model answers with knowledge: as_response, plus the references (without
    `file`) at the top level."""
    out = as_response(spec)
    knowledge = spec.get("knowledge")
    references = knowledge.get("references", []) if isinstance(knowledge, Mapping) else []
    out["references"] = [
        {"id": r["id"], "title": r.get("title") or r["id"], "sources": list(r.get("sources", []))}
        for r in references
    ]
    return out


__all__ = [
    "REFERENCE_FILE",
    "ReferenceResponse",
    "SkillSpecCitedResponse",
    "as_cited_response",
    "nest_references",
    "NOT_ASKED",
    "NOT_ASKED_SKILL",
    "SkillSpecDraft",
    "SkillSpecResponse",
    "as_response",
    "draft_model",
    "relax",
]
