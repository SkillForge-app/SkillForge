"""Generate one SkillSpec candidate from an AI-24 priority row."""

import html
import json
from collections.abc import Mapping
from typing import Any

from core.agents.spec_draft import SkillSpecCitedResponse, nest_references
from core.analysis import screen_spec
from core.knowledge import UNTRUSTED_DATA_RULE
from core.llm import complete
from core.optimizer.candidate import validate_candidate
from core.optimizer.priorities import OptimizationWorkItem
from core.spec import SkillSpec

PROMPT_ID = "optimizer/revise"


class CandidateGenerationError(ValueError):
    """The requested priority row lacks input needed for a safe candidate."""


def _untrusted_block(name: str, value: str) -> str:
    return f"<untrusted_{name}>\n{html.escape(value, quote=False)}\n</untrusted_{name}>"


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
) -> SkillSpec:
    """Generate and validate one candidate; it remains the original version until it wins.

    This makes one generation model call and safety-screens the result. It never writes a release
    or changes the source spec.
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
            "untrusted_rule": UNTRUSTED_DATA_RULE,
            "spec_block": _untrusted_block("skill_spec", spec_json),
            "priority_block": _untrusted_block("priority", priority_json),
            "analysis_block": _untrusted_block("benchmark_analysis", analysis_json),
        },
        SkillSpecCitedResponse,
    )
    candidate_data = _merge_response(original, response.model_dump(mode="json"))
    candidate = validate_candidate(original, candidate_data)
    await screen_spec(candidate)
    return candidate
