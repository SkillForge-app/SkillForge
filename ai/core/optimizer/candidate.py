"""Validate an optimizer-generated SkillSpec candidate before evaluation."""

from collections.abc import Mapping
from typing import Any

from core.spec import Issue, SkillSpec, validate_spec


class CandidateValidationError(ValueError):
    """A generated candidate is invalid or changes immutable skill identity/safety."""

    def __init__(self, issues: tuple[Issue, ...]) -> None:
        self.issues = issues
        super().__init__("; ".join(str(issue) for issue in issues))


def validate_candidate(original: SkillSpec, candidate_data: Mapping[str, Any]) -> SkillSpec:
    """Validate a candidate and preserve its identity, targets, and existing must guardrails.

    A candidate remains the same skill version until it passes the benchmark comparison; version
    creation is a later step. Any schema or cross-field errors are returned as stable Issues.
    """
    result = validate_spec(candidate_data)
    if not result.ok or result.spec is None:
        raise CandidateValidationError(result.errors)

    candidate = result.spec
    identity_paths = {
        "/spec_version": (original.spec_version, candidate.spec_version),
        "/skill/name": (original.skill.name, candidate.skill.name),
        "/skill/version": (original.skill.version, candidate.skill.version),
        "/skill/kind": (original.skill.kind, candidate.skill.kind),
        "/skill/domain": (original.skill.domain, candidate.skill.domain),
        "/targets": (original.targets, candidate.targets),
    }
    issues = [
        Issue(path, "optimizer_identity_changed", "optimizer must preserve this field")
        for path, (before, after) in identity_paths.items()
        if before != after
    ]

    required_guardrails = {
        item.id: item
        for item in original.guardrails
        if item.severity == "must"
    }
    candidate_guardrails = {item.id: item for item in candidate.guardrails}
    for guardrail_id, guardrail in sorted(required_guardrails.items()):
        if candidate_guardrails.get(guardrail_id) == guardrail:
            continue
        issues.append(
            Issue(
                "/guardrails",
                "must_guardrail_weakened",
                f"existing must guardrail {guardrail_id} must remain unchanged",
            )
        )
    if issues:
        raise CandidateValidationError(tuple(issues))
    return candidate
