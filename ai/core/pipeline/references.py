"""Reference files on the live design path (AI-13 in RealPipeline.design).

    written = await write_reference_files(result, existing_names=names)
    written.spec        # the spec, without the references that got no file
    written.files       # {"references/<id>.md": Markdown}: one file per reference of written.spec

The Architect cites passages; the reference writer (core.agents.writers.references) turns each
reference's evidence into a file of cited claims, one write and at most one repair call per file.
A reference whose file comes back empty (no evidence, no valid reply, every claim dropped, or the
writer refused) is dropped from the spec, with the procedures' `uses` of it and the sources only
it cited, so the package never names a file it does not hold. Each drop is a `reference_dropped`
warning. The support check (weak-claim flags) is not run here: it only annotates claims for the
evaluation reports and never changes a file.
"""

from collections.abc import Collection
from dataclasses import dataclass, field

from core.agents import ArchitectResult
from core.agents.writers import WriterRefused, write_references
from core.spec import Issue, SkillSpec, validate_spec

REFERENCE_DROPPED = "reference_dropped"


class ReferencesInvalid(Exception):
    """The spec without the dropped references no longer validates (a bug, never expected)."""

    def __init__(self, issues: tuple[Issue, ...]) -> None:
        super().__init__("the spec without the dropped references is not valid")
        self.issues = issues


@dataclass(frozen=True)
class WrittenReferences:
    spec: SkillSpec
    files: dict[str, str] = field(default_factory=dict)
    issues: tuple[Issue, ...] = ()  # one reference_dropped warning per dropped reference


async def write_reference_files(
    result: ArchitectResult, *, existing_names: Collection[str] = ()
) -> WrittenReferences:
    """A file for every reference of a valid Architect result, or the reference is dropped.

    WriterUnavailable (provider down), BudgetExceeded and DeadlineExceeded are raised, as from any
    model call of the step. WriterRefused drops every reference: the skill is still valid
    without them. Raises ReferencesInvalid if the pruned spec does not validate."""
    assert result.ok and result.spec is not None, "only for a valid Architect result"
    spec = result.spec
    references = spec.knowledge.references
    if not references:
        return WrittenReferences(spec)
    try:
        written = await write_references(spec, result.passages, result.evidence, support=False)
    except WriterRefused:
        files: dict[str, str] = {}
        reasons = {ref.id: "writer_refused" for ref in references}
    else:
        files = {f.path: f.markdown for f in written if f.ok}
        reasons = {
            f.reference_id: (f.issues[0].code if f.issues else "no_claim_kept")
            for f in written
            if not f.ok
        }
    if not reasons:
        return WrittenReferences(spec, files)
    issues = tuple(
        Issue(
            f"/knowledge/references/{i}",
            REFERENCE_DROPPED,
            f"reference {ref.id!r} got no file ({reasons[ref.id]}) and was dropped",
            "warning",
        )
        for i, ref in enumerate(references)
        if ref.id in reasons
    )
    return WrittenReferences(drop_references(spec, set(reasons), existing_names), files, issues)


def drop_references(
    spec: SkillSpec, drop: Collection[str], existing_names: Collection[str] = ()
) -> SkillSpec:
    """The spec without the references in `drop`, their ids in the procedures' `uses`, and the
    sources no remaining reference cites. Validated again; raises ReferencesInvalid if not."""
    data = spec.model_dump(mode="json", exclude_none=True)
    knowledge = data["knowledge"]
    knowledge["references"] = [r for r in knowledge["references"] if r["id"] not in drop]
    for procedure in data.get("procedures") or []:
        procedure["uses"] = [u for u in procedure.get("uses") or [] if u not in drop]
    cited = {s for r in knowledge["references"] for s in r.get("sources") or []}
    data["sources"] = [s for s in data.get("sources") or [] if s["id"] in cited]
    checked = validate_spec(data, existing_names=existing_names)
    if not checked.ok or checked.spec is None:
        raise ReferencesInvalid(checked.errors)
    return checked.spec
