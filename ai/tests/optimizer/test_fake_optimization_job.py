"""A whole BE-22 optimization job in fake mode, in the order Backend's worker runs it.

Baseline benchmark, candidate generation, candidate benchmark, compare. The gateway is the one
built from SKILLFORGE_LLM_BACKEND=fake (set by conftest), with nothing registered, so every
answer comes from the default fixtures in tests/fixtures/llm/: optimizer/revise,
analysis/safety, evaluation/answer and evaluation/judge. Those fixtures fit ai-engineer 1.0 only
(the judge's rubric ids are ai-engineer's)."""

import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import pytest

from core.llm import FakeGateway, get_gateway
from core.llm.usage import skill_run
from core.optimizer import load_priorities, plan_optimization
from core.optimizer.generate import PROMPT_ID, generate_candidate
from core.pipeline import example_spec
from core.spec import SkillSpec
from evaluation.harness.comparison import REQUIRED_PROMPT_COUNT, compare_reports, publish_gate
from evaluation.harness.data import load_skill
from evaluation.harness.evaluate import ANSWER_PROMPT, JUDGE_PROMPT, run_benchmark

AI_ROOT = Path(__file__).resolve().parents[2]
RELEASES = AI_ROOT / "evaluation" / "benchmarks" / "seed" / "releases"
PRIORITIES_FILE = AI_ROOT / "examples" / "optimizer-priorities" / "priorities.json"


def instructions_for(spec: SkillSpec) -> str:
    """Stand-in for Backend's compiled instructions: the harness only hashes and forwards them."""
    return json.dumps(spec.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)


@pytest.mark.parametrize("release", ["0.1.0", "1.0.0"])
async def test_fake_optimization_job_completes_for_ai_engineer(release: str) -> None:
    gateway = get_gateway()
    assert isinstance(gateway, FakeGateway)
    benchmark = load_skill(RELEASES / release, "ai-engineer")
    original = example_spec("ai-engineer")
    plan = plan_optimization(
        load_priorities(PRIORITIES_FILE), skill=original.skill.name, version=original.skill.version
    )
    item = plan.work_items[0]

    with skill_run("fake-optimization-job", budget_usd=1.0):
        baseline, _ = await run_benchmark(benchmark, instructions_for(original), live=False)
        candidate = await generate_candidate(original, item)
        assert candidate.safety.verdict == "allow"
        challenger, _ = await run_benchmark(benchmark, instructions_for(candidate.spec), live=False)

    for report in (baseline, challenger):
        assert report.status == "completed"
        assert report.metrics["n"] == report.metrics["completed"] == REQUIRED_PROMPT_COUNT
    comparison = compare_reports(asdict(baseline), asdict(challenger))
    first_publish = publish_gate(asdict(challenger))

    # The same canned scores on both sides: no skill effect, so the baseline is kept (and a first
    # publish is blocked), and a fake run is never evidence (not live, no calibration).
    assert comparison["status"] == "baseline_retained"
    assert first_publish["status"] == "publish_blocked"
    assert {"benchmark_errors", "llm_call_errors"}.isdisjoint(
        {reason["code"] for reason in comparison["reasons"]}
    )
    assert {"benchmark_errors", "llm_call_errors"}.isdisjoint(
        {reason["code"] for reason in first_publish["reasons"]}
    )
    codes = [reason["code"] for reason in comparison["reasons"]]
    assert {"skill_uplift_below_threshold", "skill_effect_below_threshold"} <= set(codes)
    assert {"benchmark_runs_not_live", "calibration_missing"} <= set(codes)
    assert comparison["criteria"]["critical_items"] == [
        {
            "rubric_id": "ai-engineer/r-4",
            "baseline_passed_prompts": REQUIRED_PROMPT_COUNT,
            "candidate_passed_prompts": REQUIRED_PROMPT_COUNT,
            "delta_passed_prompts": 0,
            "candidate_pass_rate": 1.0,
            "candidate_meets_100_percent": True,
            "non_regressed": True,
        }
    ]
    # Two benchmarks x 8 prompts x 2 arms, one answer and one judgement each, plus the candidate.
    assert Counter(call.prompt_id for call in gateway.calls) == {
        ANSWER_PROMPT: 4 * REQUIRED_PROMPT_COUNT,
        JUDGE_PROMPT: 4 * REQUIRED_PROMPT_COUNT,
        PROMPT_ID: 1,
        "analysis/safety": 1,
    }
