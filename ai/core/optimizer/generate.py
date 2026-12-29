"""Generate one SkillSpec candidate from an AI-24 priority row."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from core.agents.spec_draft import SkillSpecCitedResponse, nest_references
from core.analysis import SafetyDecision, screen_spec
from core.llm import complete
from core.optimizer.candidate import validate_candidate
from core.optimizer.priorities import OptimizationWorkItem
from core.spec import SkillSpec

PROMPT_ID = "optimizer/revise"


class CandidateGenerationError(ValueError):
    """The requested priority row lacks input needed for a safe candidate."""


@dataclass(frozen=True)
class CandidateResult:
    """A validated candidate and the safety decision that cleared it."""

    spec: SkillSpec
    safety: SafetyDecision


def _untrusted_block(name: str, value: str) -> str:
    closing_tag = f"</untrusted_{name}>"
    escaped_closing_tag = closing_tag.replace("</", "<\\/", 1)
    return f"<untrusted_{name}>\n{value.replace(closing_tag, escaped_closing_tag)}\n{closing_tag}"


def _restore_block_delimiters(value: Any) -> Any:
    if isinstance(value, str):
        for name in ("skill_spec", "priority", "benchmark_analysis"):
            closing_tag = f"</untrusted_{name}>"
            value = value.replace(closing_tag.replace("</", "<\\/", 1), closing_tag)
        return value
    if isinstance(value, list):
        return [_restore_block_delimiters(item) for item in value]
    if isinstance(value, dict):
        return {key: _restore_block_delimiters(item) for key, item in value.items()}
    return value


def _merge_response(original: SkillSpec, reply: Mapping[str, Any]) -> dict[str, Any]:
    """Apply the architect-compatible response while retaining omitted contract fields."""
    candidate = original.model_dump(mode="json")
    normalized = nest_references(reply)
    for key, value in normalized.items():
        if key in {"skill", "knowledge"}:
            candidate[key].update(value)
        else:
            candidate[key] = value
    return candidate


async def generate_candidate(
    original: SkillSpec,
    item: OptimizationWorkItem,
    *,
    benchmark_analysis: str | None = None,
) -> CandidateResult:
    """Generate and validate one candidate; it remains the original version until it wins.

    This makes one generation model call and safety-screens the result. It never writes a release
    or changes the source spec. The returned safety decision is the one produced by that screen.
    """
    priority = item.priority
    if priority.skill != original.skill.name or priority.version != original.skill.version:
        raise CandidateGenerationError("priority row does not match the supplied SkillSpec")
    if item.needs_benchmark_analysis and not (benchmark_analysis or "").strip():
        raise CandidateGenerationError("this priority requires AI-16 benchmark failure analysis")

    spec_json = json.dumps(original.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
    priority_json = json.dumps(priority.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
    analysis_json = json.dumps(benchmark_analysis, ensure_ascii=False)
    response = await complete(
        PROMPT_ID,
        {
            "spec_block": _untrusted_block("skill_spec", spec_json),
            "priority_block": _untrusted_block("priority", priority_json),
            "analysis_block": _untrusted_block("benchmark_analysis", analysis_json),
        },
        SkillSpecCitedResponse,
    )
    reply = _restore_block_delimiters(response.model_dump(mode="json"))
    candidate_data = _merge_response(original, reply)
    candidate = validate_candidate(original, candidate_data)
    safety = await screen_spec(candidate)
    return CandidateResult(spec=candidate, safety=safety)
