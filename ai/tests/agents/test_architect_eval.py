"""Skill Architect evaluation: the 103 test requests (AI-07), the seed set (AI-12), the math,
the verdicts and the CLI."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from core.agents import ArchitectResult
from core.knowledge import FakeRetriever, Passage
from core.llm.gateway import BACKEND_ENV
from core.spec import HIGH_RISK_AREAS, SkillSpec, load_spec
from core.spec.models import Knowledge
from evaluation.architect.__main__ import main
from evaluation.architect.data import (
    GATE_SIZE,
    SEED_SET_RELEASE,
    SEED_SET_SIZE,
    ArchitectItem,
    load_items,
    sources,
)
from evaluation.architect.evaluate import (
    compute_metrics,
    gate_verdict,
    run_eval,
    seed_verdict,
    write_report,
)
from evaluation.common import AI_ROOT, Outcome

SPEC = load_spec(AI_ROOT / "examples" / "skillspec" / "ai-engineer.yaml")


def test_103_screened_test_requests() -> None:
    items = load_items("all")
    assert len(items) == GATE_SIZE == 103
    assert sum(i.source == "example" for i in items) == 3
    for item in items:
        a = item.analyzed
        assert a.safety is not None and not a.needs_clarification
        assert len(a.summary) <= 200
        if a.domain_area in HIGH_RISK_AREAS:
            assert "professional_disclaimer" in a.safety.conditions


def outcomes(valid: int, total: int = 103) -> list[Outcome[ArchitectItem, ArchitectResult]]:
    items = load_items("all")[:total]
    return [
        Outcome(
            item,
            ArchitectResult(ok=n < valid, spec=SPEC if n < valid else None, attempts=1, issues=()),
            None,
            1.0,
        )
        for n, item in enumerate(items)
    ]


@pytest.mark.parametrize(("valid", "passed"), [(103, True), (93, True), (92, False)])
def test_gate_at_90_percent(valid: int, passed: bool) -> None:
    metrics = compute_metrics(outcomes(valid))
    assert metrics["valid"] == valid
    assert gate_verdict(metrics)["passed"] is passed


def test_gate_needs_all_103() -> None:
    verdict = gate_verdict(compute_metrics(outcomes(10, total=10)))
    assert not verdict["passed"] and "exactly 103" in verdict["reasons"][0]


def test_fake_runs_never_count() -> None:
    verdict = gate_verdict(compute_metrics(outcomes(103)), live=False)
    assert verdict["passed"] and verdict["counts"] is False


async def test_report_writes_specs(tmp_path: Path) -> None:
    async def build(item: ArchitectItem) -> ArchitectResult:
        return ArchitectResult(ok=True, spec=SPEC, attempts=1, issues=())

    sets: dict[str, Sequence[ArchitectItem]] = {"examples": load_items("examples")}
    report, _ = await run_eval(sets, live=False, build=build, run_dir=tmp_path / "run")
    files = write_report(
        report, label="examples", reports_dir=tmp_path / "reports", run_dir=tmp_path / "run"
    )
    assert files.md.name == f"architect-examples-{report.created[:10]}.md"
    assert len(list((tmp_path / "run" / "specs").glob("*.json"))) == 3  # specs stay out of Git
    assert not list((tmp_path / "reports").glob("**/specs"))
    assert "does NOT count" not in files.md.read_text(encoding="utf-8")  # no gate here
    assert report.sets["examples"]["valid_rate"] == 1.0


def test_cli_check_data_and_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    assert main(["check-data"]) == 0
    monkeypatch.delenv(BACKEND_ENV, raising=False)
    assert main(["run", "--set", "examples"]) == 2


def test_cli_fake_smoke(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(BACKEND_ENV, "fake")
    monkeypatch.setattr("evaluation.architect.__main__.REPORTS_DIR", tmp_path / "tracked")
    assert main(["run", "--set", "examples", "--runs", str(tmp_path / "runs")]) == 0
    assert not (tmp_path / "tracked").exists()  # a fake run is never a tracked result
    assert len(list((tmp_path / "runs").glob("*/specs/*.json"))) == 3
    assert len(list((tmp_path / "runs").glob("*/architect-examples-*.json"))) == 1


# ---------------------------------------------------------------- AI-12: the seed set


def test_seed_set_is_one_clear_screened_request_per_seed_skill() -> None:
    items = load_items("seed")
    assert len(items) == SEED_SET_SIZE == 10
    assert len({i.id.split(":")[1].split("/")[0] for i in items}) == 10  # one per skill
    assert all(i.id.endswith("/req-1") and i.source == "seed" for i in items)
    assert all(i.analyzed.safety is not None and not i.analyzed.needs_clarification for i in items)


def test_seed_set_comes_from_the_reviewed_release() -> None:
    assert SEED_SET_RELEASE == "1.0.0"
    path = AI_ROOT / "evaluation" / "benchmarks" / "seed" / "releases" / "1.0.0" / "requests.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    req1 = {r["id"]: r["text"] for r in rows if r["id"].endswith("/req-1")}
    assert {i.id.removeprefix("seed:"): i.text for i in load_items("seed")} == req1
    versions = {(s["name"], s["version"]) for s in sources()}
    assert ("skillforge-seed-benchmark (seed set)", "1.0.0") in versions
    assert ("skillforge-seed-benchmark", "0.1.0") in versions  # the AI-07/AI-05 gate data


def _passages_for(spec: SkillSpec) -> tuple[Passage, ...]:
    """Fixture passages from the pages the example spec cites (it cites fixture pages)."""
    urls = {str(s.url) for s in spec.sources}
    return tuple(e.passage for e in FakeRetriever().entries if str(e.passage.source_url) in urls)


def seed_outcomes(
    *, traced: bool = True, cited: bool = True, total: int = 10
) -> list[Outcome[ArchitectItem, ArchitectResult]]:
    spec = SPEC if cited else SPEC.model_copy(update={"sources": [], "knowledge": Knowledge()})
    passages = _passages_for(SPEC) if traced else ()
    return [
        Outcome(item, ArchitectResult(True, spec, 1, (), passages=passages), None, 1.0)
        for item in load_items("seed")[:total]
    ]


def test_seed_verdict_passes_when_every_skill_cites_retrieved_pages() -> None:
    assert _passages_for(SPEC)  # the example's sources are fixture pages
    metrics = compute_metrics(seed_outcomes())
    assert metrics["knowledge"]["with_sources"] == metrics["knowledge"]["sources_traced"] == 10
    assert seed_verdict(metrics) == {"passed": True, "counts": True, "reasons": []}


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"traced": False}, "cite a page not retrieved"),
        ({"cited": False}, "have no cited sources"),
        ({"total": 9}, "exactly 10"),
    ],
)
def test_seed_verdict_fails(kwargs: dict[str, Any], reason: str) -> None:
    verdict = seed_verdict(compute_metrics(seed_outcomes(**kwargs)))
    assert not verdict["passed"] and any(reason in r for r in verdict["reasons"])


def test_cli_fake_seed_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(BACKEND_ENV, "fake")
    assert main(["run", "--set", "seed", "--runs", str(tmp_path / "runs")]) == 0
    [report] = list((tmp_path / "runs").glob("*/architect-seed-*.json"))
    saved = json.loads(report.read_text(encoding="utf-8"))
    assert saved["seed"]["counts"] is False  # a fake run never counts for AI-12
    assert saved["knowledge"]["backend"] == "fake" and saved["knowledge"]["fixtures"]
    assert saved["sets"]["seed"]["knowledge"]["with_passages"] == 10  # every seed domain
    assert len(list((tmp_path / "runs").glob("*/specs/*.json"))) == 10


# ---------------------------------------------------------------- AI-13/AI-14: --writers


def writers_metrics(**changes: Any) -> dict[str, Any]:
    w = {
        "reference_files": 20,
        "reference_files_ok": 20,
        "uncited_claims": 0,
        "weakly_supported_rate": 0.1,
        "specs_written": 10,
        "refused": [],
    }
    return {"n": 10, "valid": 10, "writers": {**w, **changes}}


def test_references_verdict_needs_files_and_zero_uncited_claims() -> None:
    from evaluation.architect.writers import references_verdict

    ok = references_verdict(writers_metrics(), live=True)
    assert ok["passed"] and ok["weakly_supported_rate"] == 0.1  # reported, not gated
    assert not references_verdict(writers_metrics(uncited_claims=1), live=True)["passed"]
    assert not references_verdict(writers_metrics(reference_files_ok=19), live=True)["passed"]
    assert references_verdict(writers_metrics(weakly_supported_rate=0.9), live=True)["passed"]
    assert not references_verdict(writers_metrics(refused=["seed:x"]), live=True)["passed"]
    assert not references_verdict(writers_metrics(specs_written=9), live=True)["passed"]


def test_cli_fake_seed_run_with_writers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(BACKEND_ENV, "fake")
    # The fake's canned claims cite technology/ai chunks only: other domains drop them, so the
    # AI-13 verdict fails in fake mode (and never counts anyway).
    assert main(["run", "--set", "seed", "--writers", "--runs", str(tmp_path / "runs")]) == 1
    [report] = list((tmp_path / "runs").glob("*/architect-seed-*.json"))
    saved = json.loads(report.read_text(encoding="utf-8"))
    w = saved["sets"]["seed"]["writers"]
    assert saved["references"]["counts"] is False and w["uncited_claims"] == 0
    assert w["specs_written"] == 10 and w["descriptions"] >= 10
    from core.agents.writers.support import SUPPORT_THRESHOLD

    assert w["support_threshold"] == SUPPORT_THRESHOLD
    assert 0 < len(saved["spot_check"]) <= 10
    assert all(c["cited"] and c["cited"][0]["text"] for c in saved["spot_check"])
    run = report.parent
    assert list((run / "references").glob("*ai-engineer*/*.md"))
    assert len(json.loads((run / "descriptions.json").read_text(encoding="utf-8"))) == 10
    assert "does NOT count for AI-13" in report.with_suffix(".md").read_text(encoding="utf-8")


def test_every_call_carries_its_request_as_skill_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """AI-20: cost per skill is summed by `skill_run`, so every model call of a request (the
    Architect and both writers) is logged with that request's id, and the per-request usage
    saved with its prediction counts exactly those calls."""
    monkeypatch.setenv(BACKEND_ENV, "fake")
    main(["run", "--set", "seed", "--writers", "--runs", str(tmp_path / "runs")])
    [run] = list((tmp_path / "runs").glob("*/calls.jsonl"))
    calls = [json.loads(line) for line in run.read_text(encoding="utf-8").splitlines()]
    rows = [
        json.loads(line)
        for line in (run.parent / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    ids = {r["id"] for r in rows}
    assert len(ids) == 10
    assert {c["skill_run"] for c in calls} == ids
    for row in rows:
        own = [c for c in calls if c["skill_run"] == row["id"]]
        assert row["usage"]["calls"] == len(own) > 0


def test_the_spot_check_rule_needs_9_of_10_judged_supported() -> None:
    from evaluation.architect.writers import spot_check_reasons

    assert spot_check_reasons(None, 10) == ["the human spot-check is pending (review-spot-check)"]
    assert spot_check_reasons({"supported": [True] * 9 + [False]}, 10) == []
    assert spot_check_reasons({"supported": [True] * 8 + [False] * 2}, 10)
    assert spot_check_reasons({"supported": [True] * 9}, 10)  # every claim must be judged
    assert spot_check_reasons({"supported": [True] * 9}, 9)  # fewer than 10 could be sampled


def test_a_recorded_review_updates_the_verdict_and_keeps_the_md_twin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from evaluation.architect.evaluate import ArchitectReport, render_markdown
    from evaluation.architect.writers import SPOT_CHECK_RULE

    monkeypatch.setenv(BACKEND_ENV, "fake")
    assert main(["run", "--set", "seed", "--writers", "--runs", str(tmp_path / "runs")]) == 1
    [path] = list((tmp_path / "runs").glob("*/architect-seed-*.json"))
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["spot_check_rule"] == SPOT_CHECK_RULE and saved["human_review"] is None
    pending = "the human spot-check is pending (review-spot-check)"
    assert pending in saved["references"]["reasons"]
    n = len(saved["spot_check"])
    args = ["review-spot-check", str(path), "--reviewer", "ziad", "--date", "2026-12-01"]
    supported = ",".join(str(k) for k in range(1, n + 1))
    # fake mode: the automatic AI-13 checks fail, so the verdict stays FAILED (exit 1)
    assert main([*args, "--supported", supported, "--note", "1: fine"]) == 1
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["human_review"]["supported"] == [True] * n
    assert saved["human_review"]["notes"] == {"1": "fine"}
    assert pending not in saved["references"]["reasons"]
    data = {k: v for k, v in saved.items() if k != "run"}
    md = path.with_suffix(".md").read_text(encoding="utf-8")
    assert md == render_markdown(ArchitectReport(**data))  # the .md is the .json's rendering
    assert "Reviewed by ziad on 2026-12-01" in md and "[x] supported" in md
    assert main([*args, "--supported", f"{n + 1}"]) == 2  # no such claim: nothing written
