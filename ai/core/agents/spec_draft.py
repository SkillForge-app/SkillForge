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
from core.spec.models import SkillMeta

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


def as_response(spec: Mapping[str, Any]) -> dict[str, Any]:
    """A spec (e.g. from YAML or a test) as the model answers: without the NOT_ASKED fields."""
    out = {k: v for k, v in spec.items() if k not in NOT_ASKED}
    if isinstance(out.get("skill"), Mapping):
        out["skill"] = {k: v for k, v in out["skill"].items() if k not in NOT_ASKED_SKILL}
    return out


__all__ = [
    "NOT_ASKED",
    "NOT_ASKED_SKILL",
    "SkillSpecDraft",
    "SkillSpecResponse",
    "as_response",
    "draft_model",
    "relax",
]
