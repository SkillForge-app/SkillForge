"""evaluation.harness.cross_labels with fake gateways: no network, no cost."""

import asyncio
import json
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, TypeVar

import pytest
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError

import evaluation.harness.__main__ as harness_cli
from core.llm import FakeGateway, load_config, use_fake
from evaluation.benchmarks.dataset import PromptRecord, RubricRecord, SkillRecord
from evaluation.common import text_sha256
from evaluation.harness import cross_labels
from evaluation.harness.__main__ import main as harness_main
from evaluation.harness.comparison import load_prompt_results, publish_gate
from evaluation.harness.cross_labels import (
    DISAGREEMENTS,
    LABEL_REPORT,
    LABELER,
    MODEL_LABELS,
    check_answered_by,
    check_labeler_role,
    label_answers,
    labeler_config,
    load_run,
    main,
    render_disagreements,
    run_answers_sha256,
)
from evaluation.harness.data import (
    CalibrationLabel,
    SkillBenchmark,
    label_answers_sha256,
    labels_provenance,
    load_calibration,
)
from evaluation.harness.evaluate import (
    calibrate_judge,
    calibration_status,
    run_benchmark,
    write_report,
)
from evaluation.harness.ledger import CallLedger, CallTrace

T = TypeVar("T", bound=BaseModel)
R1, R2 = "test-skill/r-1", "test-skill/r-2"
SCHEMA_PATH = Path(__file__).resolve().parents[2] / "evaluation" / "harness" / "report.schema.json"


@dataclass
class ScriptedFake(FakeGateway):
    """The real FakeGateway (prompt rendering, CallRecords, cost, budget) with judge-shaped
    output computed from the inputs: `passed(answer, rubric_id, model_role)`."""

    passed: Callable[[str, str, str], bool] = lambda answer, rubric_id, role: True

    async def complete(
        self,
        prompt_id: str,
        inputs: Mapping[str, Any],
        output_model: type[T],
        *,
        model_role: str | None = None,
    ) -> T:
        role = model_role or ("judge" if prompt_id == "evaluation/judge" else "default")

        def produce() -> T:
            if prompt_id == "evaluation/answer":
                arm = "WITH" if inputs["skill_instructions"] else "WITHOUT"
                return output_model.model_validate({"answer": f"{arm} answer: {inputs['request']}"})
            scores = [
                {
                    "rubric_id": item["id"],
                    "passed": self.passed(inputs["answer"], item["id"], role),
                    "rationale": f"RATIONALE-{role}",
                }
                for item in json.loads(inputs["rubric"])
            ]
            return output_model.model_validate({"scores": scores})

        return self._answer(prompt_id, inputs, output_model, model_role, produce)


def labelling_fake(cost_usd: float = 0.0) -> ScriptedFake:
    """A fake gateway whose config has the labeller role, as the live label run's has."""
    return ScriptedFake(passed=judge_passes, cost_usd=cost_usd, config=labeler_config())


def judge_passes(answer: str, rubric_id: str, role: str) -> bool:
    """The judge passes WITH answers; the labeller agrees on r-1 and disagrees on r-2."""
    judged = answer.startswith("WITH ")
    return judged if role == "judge" or rubric_id == R1 else not judged


def bench() -> SkillBenchmark:
    skill = SkillRecord(
        name="test-skill",
        title="Test Skill",
        kind="task",
        domain="writing/test",
        domain_area="writing",
        risk="low",
        technical=False,
        summary="A test skill.",
        targets=["claude"],
        spec=None,
        review_status="reviewed",
        reviewer="reviewer",
    )
    prompts = tuple(
        PromptRecord(
            id=f"test-skill/p-{i}",
            skill="test-skill",
            kind="test",
            text=f"Write report {i}.",
            tags=[],
            closer_skill=None,
            domain="writing/test",
        )
        for i in range(1, 9)  # 8 prompts x 2 arms = 16 answers, as in the real run
    )
    rubric = tuple(
        RubricRecord(
            id=rid, skill="test-skill", text=f"Criterion {rid}.", type="quality", critical=rid == R1
        )  # fmt: skip
        for rid in (R1, R2)
    )
    return SkillBenchmark("test-dataset", "1.0.0", "a" * 64, skill, prompts, rubric)


@pytest.fixture(autouse=True)
def fake_backend(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", "fake")
    monkeypatch.setattr(cross_labels, "load_skill", lambda release, skill: bench())
    load_config.cache_clear()
    yield
    load_config.cache_clear()


@pytest.fixture
def run_dir(tmp_path: Path) -> Path:
    """A benchmark run made by the real harness code: 8 prompts x 2 arms."""
    fake = ScriptedFake(passed=judge_passes)
    with use_fake(fake):
        report, results = asyncio.run(
            run_benchmark(bench(), "Follow this skill.", live=False, concurrency=1)
        )
    return write_report(report, results, tmp_path / "run")


def label_cli(run_dir: Path, out: Path, *extra: str, fake: FakeGateway | None = None) -> int:
    with use_fake(fake or labelling_fake()):
        return main(
            ["label", "--run", str(run_dir), "--release", "unused", "--skill", "test-skill"]
            + ["--out", str(out), *extra]
        )


def merge_cli(run_dir: Path, labels: Path, *extra: str) -> int:
    return main(
        ["merge", "--run", str(run_dir), "--release", "unused", "--skill", "test-skill"]
        + ["--labels-dir", str(labels), *extra]
    )


def page_data(html: str) -> dict[str, Any]:
    match = re.search(r'<script type="application/json" id="data">(.*?)</script>', html, re.S)
    assert match is not None
    data: dict[str, Any] = json.loads(match.group(1))
    return data


def decisions_file(path: Path, labels: Path, value: bool = True) -> Path:
    data = page_data((labels / DISAGREEMENTS).read_text(encoding="utf-8"))
    path.write_text(
        json.dumps(
            {
                "format": data["format"],
                "page_id": data["page_id"],
                "decisions": {card["key"]: value for card in data["cards"]},
            }
        ),
        encoding="utf-8",
    )
    return path


def jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# ------------------------------------------------------------------ label


async def test_the_labeller_gets_exactly_the_judges_inputs_on_its_own_role(run_dir: Path) -> None:
    answers = load_run(run_dir, bench())
    fake = labelling_fake()
    with use_fake(fake):
        rows = await label_answers(bench(), answers, live=False, ledger=CallLedger())

    judge = ScriptedFake(passed=judge_passes)
    with use_fake(judge):
        await run_benchmark(bench(), "Follow this skill.", live=False, concurrency=1)
    judge_inputs = sorted(
        json.dumps(call.inputs, sort_keys=True)
        for call in judge.calls
        if call.prompt_id == "evaluation/judge"
    )
    label_inputs = sorted(json.dumps(call.inputs, sort_keys=True) for call in fake.calls)

    assert label_inputs == judge_inputs  # same prompt, answer and rubric JSON; nothing else
    assert {call.prompt_id for call in fake.calls} == {"evaluation/judge"}
    assert {call.model_role for call in fake.calls} == {"labeler"}
    sent = json.dumps([call.messages for call in fake.calls])
    assert "with_skill" not in sent and "without_skill" not in sent
    assert "RATIONALE-judge" not in sent  # the judge's scores are never sent
    assert [row["status"] for row in rows] == ["completed"] * 16


def test_label_cli_writes_labels_report_and_a_page_without_verdicts(
    run_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "labels"
    assert label_cli(run_dir, out, "--max-cost", "1") == 0

    report = json.loads((out / LABEL_REPORT).read_text(encoding="utf-8"))
    rows = jsonl(out / MODEL_LABELS)
    html = (out / DISAGREEMENTS).read_text(encoding="utf-8")
    data = page_data(html)

    assert report["labelled"] == 16 and report["rubric_decisions"] == 32
    assert report["disagreements"] == 16  # r-2 on every answer
    assert report["labeler"]["model"] == LABELER.model
    assert report["labeler"]["prompt"] == "evaluation/judge"
    assert report["models_answered"] == {"label": {"fake": 16}}
    assert [sorted(row["labels"]) for row in rows] == [[R1, R2]] * 16
    assert len(data["cards"]) == 16
    assert all(set(card) == {"key", "prompt", "answer", "rubric"} for card in data["cards"])
    assert {card["rubric"] for card in data["cards"]} == {f"Criterion {R2}."}
    for hidden in ("with_skill", "without_skill", "RATIONALE", "passed", '"labels"'):
        assert hidden not in html
    printed = capsys.readouterr().out
    assert "16 disagreements" in printed and "RATIONALE" not in printed and "answer:" not in printed


def test_the_page_keeps_any_answer_text_inside_its_data_block(run_dir: Path) -> None:
    answer = load_run(run_dir, bench())[0]
    hostile = replace(answer, answer="</script><script>alert(1)</script><!-- &   end")
    html = render_disagreements(bench(), [(hostile, R2)])

    assert "<script>alert" not in html
    assert page_data(html)["cards"][0]["answer"] == hostile.answer
    assert "content=\"default-src 'none'" in html  # the page cannot load or send anything


def test_the_spend_cap_stops_labelling(run_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "labels"
    fake = labelling_fake(cost_usd=0.2)
    assert label_cli(run_dir, out, "--max-cost", "0.5", fake=fake) == 1

    report = json.loads((out / LABEL_REPORT).read_text(encoding="utf-8"))
    rows = jsonl(out / MODEL_LABELS)
    # $0.20 + $0.20 fits; a third $0.20 would pass $0.50, so it and the rest are never made.
    assert len(fake.calls) == 2
    assert report["spend"]["stopped_at_cap"] is True
    assert report["status"] == "completed_with_errors"
    assert [row.get("error_code") for row in rows].count("budget_exceeded") == 14
    assert merge_cli(run_dir, out, "--adjudicator", "Reviewer A") == 2  # labels are incomplete


@pytest.mark.parametrize("extra", [["--live"], ["--max-cost", "0"]])
def test_label_cli_refuses_a_missing_or_invalid_cap_before_anything(
    monkeypatch: pytest.MonkeyPatch, run_dir: Path, tmp_path: Path, extra: list[str]
) -> None:
    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", "litellm")
    fake = ScriptedFake()
    assert label_cli(run_dir, tmp_path / "labels", *extra, fake=fake) == 2
    assert fake.calls == [] and not (tmp_path / "labels").exists()


def test_live_labelling_refuses_a_fake_runs_answers(
    monkeypatch: pytest.MonkeyPatch, run_dir: Path, tmp_path: Path
) -> None:
    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", "litellm")
    fake = ScriptedFake()
    assert label_cli(run_dir, tmp_path / "labels", "--live", "--max-cost", "1", fake=fake) == 2
    assert fake.calls == [] and not (tmp_path / "labels").exists()


def test_the_labeller_is_one_priced_non_anthropic_model_outside_models_yaml() -> None:
    assert check_labeler_role(labeler_config()) == LABELER.model
    assert "anthropic" not in LABELER.model and "claude" not in LABELER.model
    assert LABELER.fallbacks == ()
    assert load_config().info_for(LABELER.model) is not None  # priced: the cap can hold
    assert "labeler" not in load_config().roles  # production needs fallbacks on every role there


def test_an_anthropic_labeller_or_one_with_fallbacks_is_refused() -> None:
    claude = LABELER.model_copy(update={"model": "openrouter/anthropic/claude-sonnet-5.5"})
    with pytest.raises(ValueError, match="Anthropic"):
        check_labeler_role(labeler_config(claude))
    chained = LABELER.model_copy(update={"fallbacks": ("openrouter/other/model",)})
    with pytest.raises(ValueError, match="no fallbacks"):
        check_labeler_role(labeler_config(chained))


def test_a_live_label_must_come_from_the_roles_own_model() -> None:
    check_answered_by(CallTrace("m", 0, 1, 0.0), "m", live=True)
    check_answered_by(CallTrace("fake", 0, 1, 0.0), "m", live=False)
    with pytest.raises(ValueError):
        check_answered_by(CallTrace("m", 1, 2, 0.0), "m", live=True)
    with pytest.raises(ValueError):
        check_answered_by(CallTrace("other", 0, 1, 0.0), "m", live=True)


def test_load_run_refuses_another_release_or_an_edited_answer(run_dir: Path) -> None:
    with pytest.raises(ValueError, match="another benchmark release"):
        load_run(run_dir, replace(bench(), dataset_sha256="b" * 64))
    rows = jsonl(run_dir / "predictions.jsonl")
    rows[0]["arms"]["with_skill"]["answer"] += " edited"
    (run_dir / "predictions.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="hash differs"):
        load_run(run_dir, bench())


# ------------------------------------------------------------------ merge


def as_live(labels: Path) -> Path:
    """The label report as a live labelling run writes it: merge takes no other. (The labels
    themselves come from the fake gateway; only the report's mode is changed.)"""
    path = labels / LABEL_REPORT
    report = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(report | {"live": True}), encoding="utf-8")
    return labels


def merged(run_dir: Path, tmp_path: Path) -> Path:
    """A labels directory with calibration-labels.jsonl merged from a live-marked label run."""
    labels = tmp_path / "labels"
    assert label_cli(run_dir, labels, "--max-cost", "1") == 0
    as_live(labels)
    decisions = decisions_file(tmp_path / "decisions.json", labels, value=True)
    assert merge_cli(run_dir, labels, "--decisions", str(decisions), "--adjudicator", "Rev A") == 0
    return labels


def test_merge_takes_agreed_labels_and_the_persons_decisions(
    run_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    labels = merged(run_dir, tmp_path)

    path = labels / "calibration-labels.jsonl"
    records = load_calibration(path)
    summary = json.loads((labels / "calibration-labels.summary.json").read_text(encoding="utf-8"))
    source = "model:fake + human adjudication (Rev A)"

    assert len(records) == 16
    for record in records:
        assert record.labels_source == source and record.reviewer == source
        assert record.human_decided == (R2,)
        assert record.rubric_scores[R2] is True  # the person's decision
        assert record.rubric_scores[R1] is record.answer.startswith("WITH ")  # agreed label
        # the agreed label is the model's, not a human label; the person's is adjudicated
        assert record.provenance == {R1: "model", R2: "human_adjudicated"}
        assert record.decision_provenance() == record.provenance
    assert summary["labels_source"] == source
    assert (summary["rubric_decisions"], summary["human_decided"]) == (32, 16)
    assert summary["model_judge_agreed"] == 16
    assert summary["labels_provenance"]["kind"] == "hybrid"
    assert summary["labels_provenance"]["decisions"] == {
        "human": 0,
        "model": 16,
        "human_adjudicated": 16,
    }
    printed = capsys.readouterr().out
    assert "16 decided by a person" in printed and "cannot pass" in printed


def test_merge_records_the_labels_file_and_the_runs_answers(run_dir: Path, tmp_path: Path) -> None:
    labels = merged(run_dir, tmp_path)
    path = labels / "calibration-labels.jsonl"
    summary = json.loads((labels / "calibration-labels.summary.json").read_text(encoding="utf-8"))

    assert summary["labels_sha256"] == text_sha256(path)
    assert summary["answers_sha256"] == run_answers_sha256(load_run(run_dir, bench()))
    assert summary["answers_sha256"] == label_answers_sha256(load_calibration(path))
    assert summary["labels_provenance"]["answers_sha256"] == summary["answers_sha256"]


def test_a_calibration_on_merged_labels_is_measured_but_never_passes(
    run_dir: Path, tmp_path: Path
) -> None:
    records = load_calibration(merged(run_dir, tmp_path) / "calibration-labels.jsonl")
    # a judge that agrees with every label: agreement 100%, and still not passed
    agree = ScriptedFake(
        passed=lambda answer, rubric_id, role: rubric_id == R2 or answer.startswith("WITH ")
    )
    with use_fake(agree):
        result, rows = asyncio.run(calibrate_judge(bench(), records, live=False))

    assert (result.n, result.matches, result.agreement) == (32, 32, 1.0)
    assert result.passed is False
    assert result.reason == "labels are not all human (16 model, 16 human-adjudicated decisions)"
    assert calibration_status(result, labels_provenance(records)["kind"]) == "hybrid_labels"
    assert {row["label_provenance"] for row in rows if row["rubric_id"] == R1} == {"model"}
    assert {row["label_provenance"] for row in rows if row["rubric_id"] == R2} == {
        "human_adjudicated"
    }


@pytest.mark.parametrize("problem", ["fake", "completed_with_errors", "not cross_labels"])
def test_merge_refuses_a_label_report_that_is_not_live_and_completed(
    run_dir: Path, tmp_path: Path, problem: str
) -> None:
    labels = tmp_path / "labels"
    assert label_cli(run_dir, labels, "--max-cost", "1") == 0
    if problem != "fake":
        as_live(labels)
        path = labels / LABEL_REPORT
        report = json.loads(path.read_text(encoding="utf-8"))
        if problem == "completed_with_errors":
            report["status"] = problem
        else:
            report["report_type"] = "benchmark"
        path.write_text(json.dumps(report), encoding="utf-8")
    decisions = decisions_file(tmp_path / "decisions.json", labels)

    code = merge_cli(run_dir, labels, "--decisions", str(decisions), "--adjudicator", "Rev A")

    assert code == 2
    assert not (labels / "calibration-labels.jsonl").exists()


@pytest.mark.parametrize("problem", ["undecided", "unknown", "other page", "not bool", "none"])
def test_merge_refuses_incomplete_or_foreign_decisions(
    run_dir: Path, tmp_path: Path, problem: str
) -> None:
    labels = tmp_path / "labels"
    assert label_cli(run_dir, labels, "--max-cost", "1") == 0
    as_live(labels)
    path = decisions_file(tmp_path / "decisions.json", labels)
    data = json.loads(path.read_text(encoding="utf-8"))
    first = next(iter(data["decisions"]))
    if problem == "undecided":
        del data["decisions"][first]
    elif problem == "unknown":
        data["decisions"]["0" * 16] = True
    elif problem == "other page":
        data["page_id"] = "0" * 16
    elif problem == "not bool":
        data["decisions"][first] = "true"
    path.write_text(json.dumps(data), encoding="utf-8")
    extra = [] if problem == "none" else ["--decisions", str(path)]
    assert merge_cli(run_dir, labels, *extra, "--adjudicator", "Rev A") == 2
    assert not (labels / "calibration-labels.jsonl").exists()


def test_merge_refuses_labels_made_on_another_run(run_dir: Path, tmp_path: Path) -> None:
    labels = tmp_path / "labels"
    assert label_cli(run_dir, labels, "--max-cost", "1") == 0
    as_live(labels)
    decisions = decisions_file(tmp_path / "decisions.json", labels)
    with (run_dir / "predictions.jsonl").open("a", encoding="utf-8") as file:
        file.write("\n")  # same answers, different file
    code = merge_cli(run_dir, labels, "--decisions", str(decisions), "--adjudicator", "Rev A")
    assert code == 2


# ------------------------------------------------------------------ calibrate on merged labels


def calibrate_cli(labels: Path, out: Path) -> int:
    with use_fake(ScriptedFake(passed=judge_passes)):
        return harness_main(
            ["calibrate", "--release", "unused", "--skill", "test-skill"]
            + ["--labels", str(labels), "--out", str(out)]
        )


@pytest.fixture
def harness_bench(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(harness_cli, "load_skill", lambda release, skill: bench())


@pytest.mark.usefixtures("harness_bench")
def test_calibrate_records_hybrid_labels_with_a_distinct_status(
    run_dir: Path, tmp_path: Path
) -> None:
    path = merged(run_dir, tmp_path) / "calibration-labels.jsonl"

    assert calibrate_cli(path, tmp_path / "calibration") == 1
    report = json.loads((tmp_path / "calibration" / "calibration.json").read_text("utf-8"))
    md = (tmp_path / "calibration" / "calibration.md").read_text("utf-8")

    assert report["status"] == "hybrid_labels"
    assert report["result"]["passed"] is False
    assert report["labels_provenance"] == {
        "kind": "hybrid",
        "decisions": {"human": 0, "model": 16, "human_adjudicated": 16},
        "answers_sha256": run_answers_sha256(load_run(run_dir, bench())),
    }
    assert "- Label provenance: hybrid (0 human, 16 model, 16 human-adjudicated" in md
    # not all human: the metric is never called judge-human agreement (Yousef, #159)
    assert report["agreement_label"] == "Label agreement (not all human)"
    assert "- Label agreement (not all human): " in md
    assert "judge-human" not in md.lower()
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER).validate(
        report
    )
    for row in jsonl(tmp_path / "calibration" / "comparisons.jsonl"):
        Draft202012Validator(schema).validate(row)


@pytest.mark.usefixtures("harness_bench")
@pytest.mark.parametrize("problem", ["no summary", "edited labels", "other answers", "release"])
def test_calibrate_refuses_merged_labels_whose_hashes_do_not_match(
    run_dir: Path, tmp_path: Path, problem: str
) -> None:
    labels = merged(run_dir, tmp_path)
    path = labels / "calibration-labels.jsonl"
    summary_file = labels / "calibration-labels.summary.json"
    summary = json.loads(summary_file.read_text(encoding="utf-8"))
    if problem == "no summary":
        summary_file.unlink()
    elif problem == "edited labels":
        rows = jsonl(path)
        rows[0]["rubric_scores"][R1] = not rows[0]["rubric_scores"][R1]
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    elif problem == "other answers":  # the labels file as merge wrote it, the summary another's
        summary["answers_sha256"] = "0" * 64
        summary_file.write_text(json.dumps(summary), encoding="utf-8")
    else:
        summary["dataset_sha256"] = "b" * 64
        summary_file.write_text(json.dumps(summary), encoding="utf-8")

    assert calibrate_cli(path, tmp_path / "calibration") == 2
    assert not (tmp_path / "calibration").exists()


# ------------------------------------------------------------------ label records


BASE_LABEL = {
    "prompt_id": "p",
    "prompt": "Request.",
    "condition": "with_skill",
    "answer": "Answer.",
    "rubric_scores": {R1: True, R2: False},
    "reviewer": "reviewer-1",
}


def test_label_records_keep_their_old_shape_and_check_the_new_fields() -> None:
    base = BASE_LABEL
    assert CalibrationLabel.model_validate(base).labels_source is None
    CalibrationLabel.model_validate(base | {"labels_source": "model:x", "human_decided": [R2]})
    with pytest.raises(ValidationError, match="unscored"):
        CalibrationLabel.model_validate(
            base | {"labels_source": "model:x", "human_decided": ["r-9"]}
        )
    with pytest.raises(ValidationError, match="needs labels_source"):
        CalibrationLabel.model_validate(base | {"human_decided": [R2]})


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        # a person's own labels, no other source: E20-era hand labels
        ({}, {R1: "human", R2: "human"}),
        # E21's shape: a human labels_source naming every item as a person's decision
        (
            {"labels_source": "human: Reviewer (all), no AI", "human_decided": [R1, R2]},
            {R1: "human", R2: "human"},
        ),
        # a merge file written before provenance existed: agreed items are the model's
        (
            {"labels_source": "model:x + human adjudication (A)", "human_decided": [R2]},
            {R1: "model", R2: "human_adjudicated"},
        ),
        ({"labels_source": "model:x + human adjudication (A)"}, {R1: "model", R2: "model"}),
        (
            {
                "labels_source": "model:x + human adjudication (A)",
                "human_decided": [R2],
                "provenance": {R1: "model", R2: "human_adjudicated"},
            },
            {R1: "model", R2: "human_adjudicated"},
        ),
    ],
)
def test_each_decisions_provenance(fields: dict[str, Any], expected: dict[str, str]) -> None:
    assert CalibrationLabel.model_validate(BASE_LABEL | fields).decision_provenance() == expected


@pytest.mark.parametrize(
    ("fields", "match"),
    [
        ({"provenance": {R1: "human"}}, "exactly the scored rubric ids"),
        ({"provenance": {R1: "human", R2: "model"}}, "needs labels_source"),
        (
            {
                "labels_source": "model:x",
                "human_decided": [R1],
                "provenance": {R1: "model", R2: "human_adjudicated"},
            },
            "disagrees with provenance",
        ),
        # a non-model source that does not account for every item: provenance unknown
        ({"labels_source": "human: A", "human_decided": [R1]}, "must list every scored"),
        ({"provenance": {R1: "human", R2: "robot"}}, "provenance"),
    ],
)
def test_label_records_with_unclear_provenance_are_refused(
    fields: dict[str, Any], match: str
) -> None:
    with pytest.raises(ValidationError, match=match):
        CalibrationLabel.model_validate(BASE_LABEL | fields)


def test_only_a_label_set_that_is_all_human_is_human() -> None:
    human = CalibrationLabel.model_validate(BASE_LABEL)
    model = CalibrationLabel.model_validate(
        BASE_LABEL | {"condition": "without_skill", "labels_source": "model:x"}
    )
    assert labels_provenance([human])["kind"] == "human"
    assert labels_provenance([human, model]) | {"answers_sha256": None} == {
        "kind": "hybrid",
        "decisions": {"human": 2, "model": 2, "human_adjudicated": 0},
        "answers_sha256": None,
    }
    assert labels_provenance([])["kind"] == "hybrid"  # nothing labelled proves nothing


# ------------------------------------------------------------------ per-prompt results (AI-159)


def test_a_benchmark_report_holds_every_rubric_decision_and_the_gate_recomputes_it(
    run_dir: Path,
) -> None:
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    results = report["metrics"]["rubric_items_by_prompt"]
    from_predictions = load_prompt_results(
        (run_dir / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    )

    assert results == from_predictions
    assert set(results) == set(report["prompt_ids"])
    assert all(set(arms[arm]) == {R1, R2} for arms in results.values() for arm in arms)
    gate = publish_gate(report)
    assert "benchmark_incomplete" not in [reason["code"] for reason in gate["reasons"]]
    assert (
        gate["criteria"]["candidate_with_skill_pass_rate"]
        == (report["metrics"]["with_skill"]["pass_rate"])
    )
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER).validate(
        report
    )
