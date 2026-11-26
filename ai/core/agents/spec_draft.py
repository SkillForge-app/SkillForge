"""SkillSpecDraft: the response schema the Skill Architect asks the model for (AI-07 fallback).

FALLBACK, prepared before the 28 Nov pilot and used only if the provider rejects the full
SkillSpec schema (an HTTP 400 on the pilot's first call). The full schema, sent as a strict
`response_format`, carries constraints the live analyzer schema never used (const, a default,
format date/uri, minItems, a \\d regex) and is about 3.5x its size; a rejection would fail every
link of the model chain and look like a provider outage.

The draft has the same structure, field names, types and enums as SkillSpec, generated from it
(so it cannot drift), but no value constraints: no patterns, lengths, item counts, formats,
const, defaults or uniqueness. Nothing is lost: the Architect still applies `enforce` and then
the full `validate_spec`, and every constraint the model breaks comes back through the repair
loop as a coded issue (path, code, message), instead of as a schema error inside the gateway.
"""

import types
from datetime import date
from functools import cache
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from pydantic import AnyUrl, BaseModel, ConfigDict, Field, create_model
from pydantic.fields import FieldInfo
from pydantic_core import PydanticUndefined

from core.spec import SkillSpec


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


SkillSpecDraft = draft_model(SkillSpec)

__all__ = ["SkillSpecDraft", "draft_model", "relax"]
