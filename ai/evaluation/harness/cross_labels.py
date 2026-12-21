"""AI-16 cross-model labels: a second, non-Anthropic model labels a benchmark run's answers, a
person decides the rubric items where it and the judge disagree, and the result becomes the
labels file for `python -m evaluation.harness calibrate`.

python -m evaluation.harness.cross_labels label --run <harness run dir> \
  --release <release dir> --skill <name> --max-cost 0.50 --concurrency 1 --live
python -m evaluation.harness.cross_labels merge --run <harness run dir> \
  --release <release dir> --skill <name> --labels-dir <label output dir> \
  --decisions <exported decisions JSON> --adjudicator <name>

label: one call per answer on the `labeler` role (LABELER below: not an Anthropic model, no
fallbacks), with the judge's own prompt (evaluation/judge) and the inputs the judge got: the
request, the answer and the rubric JSON. Neither the judge's scores nor the arm the answer came
from are sent. Writes model_labels.jsonl, label_report.json and disagreements.html: one card per
answer x rubric item where the model and the judge differ, showing the request, the answer and
the rubric item, but no verdict and no arm; its Export button saves the person's decisions.

merge: each rubric decision takes the label the model and the judge agree on, or the person's
decision where they differ. It refuses a label report that is not live and completed. Writes
calibration-labels.jsonl (labels_source "model:<model> + human adjudication (<name>)", each
decision's provenance: "model" where the model and the judge agreed, "human_adjudicated" where
the person decided) and a summary with the counts, the labels file's sha256 and the sha256 of
the run's answers. calibrate checks both hashes against what it scores, and a calibration on
these labels never passes: only a label set that is all human can (calibrate_judge). It does
not run calibrate.

Every output holds benchmark answers: keep it under evaluation/harness/runs/ (gitignored).
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from core.llm import load_config, load_prompt, track_usage
from core.llm.config import ModelConfig, ModelRole, key_env_for
from core.llm.gateway import BACKEND_ENV, set_gateway
from evaluation.common import AI_ROOT, run_all, text_sha256
from evaluation.harness.data import (
    CalibrationLabel,
    Condition,
    LabelProvenance,
    SkillBenchmark,
    answers_sha256,
    label_answers_sha256,
    labels_provenance,
    load_calibration,
    load_skill,
)
from evaluation.harness.evaluate import (
    JUDGE_PROMPT,
    JudgeResult,
    error_code_for,
    validate_calibration_labels,
)
from evaluation.harness.ledger import CallLedger, CallTrace, check_max_cost

LABEL_ROLE = "labeler"
# The labeller: deliberately not an Anthropic model, so its labels are independent of the Claude
# judge; no fallbacks, so every label comes from this one model. It is evaluation-only and so not
# in models.yaml: production refuses to start with a role there that has no fallback
# (core/ops/settings.py). Its price is in models.yaml's model_info, so the spend cap can hold.
# reasoning_effort low keeps one labelling pass of 16 answers under a $0.50 cap.
LABELER = ModelRole(
    model="openrouter/openai/gpt-6.2-sol",
    reasoning_effort="low",
    max_tokens=16000,
    timeout_s=120,
    num_retries=2,
)
CONDITIONS: tuple[Condition, ...] = ("with_skill", "without_skill")
RUNS_DIR = AI_ROOT / "evaluation" / "harness" / "runs"
DECISIONS_FORMAT = "ai16-adjudication/1"
MODEL_LABELS = "model_labels.jsonl"
LABEL_REPORT = "label_report.json"
DISAGREEMENTS = "disagreements.html"
CALIBRATION_LABELS = "calibration-labels.jsonl"
SUMMARY_SUFFIX = ".summary.json"


@dataclass(frozen=True)
class RunAnswer:
    """One arm's answer from a benchmark run, with the judge's score for every rubric item."""

    prompt_id: str
    prompt: str
    condition: Condition
    answer: str
    answer_sha256: str
    judge: dict[str, bool]


@dataclass(frozen=True)
class Card:
    """One answer x rubric item for a person to decide: no verdict, no arm."""

    key: str
    prompt: str
    answer: str
    rubric: str


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def run_answers_sha256(answers: Sequence[RunAnswer]) -> str:
    """data.answers_sha256 of a run's answers: equal to label_answers_sha256 of labels that
    carry exactly those answers."""
    return answers_sha256(
        (answer.prompt_id, answer.condition, answer.answer_sha256) for answer in answers
    )


def summary_path(labels_path: Path) -> Path:
    """Where merge writes the summary of a labels file it wrote."""
    return labels_path.with_name(labels_path.stem + SUMMARY_SUFFIX)


def check_label_report(report: Mapping[str, Any]) -> None:
    """merge takes only a live labelling run in which every answer was labelled."""
    if report.get("report_type") != "cross_labels":
        raise ValueError("the labels directory's report is not a cross_labels report")
    if report.get("live") is not True:
        raise ValueError("the model labels come from a fake run (live is not true); refusing")
    if report.get("status") != "completed":
        raise ValueError(
            f"the labelling run did not complete (status {report.get('status')!r}); refusing"
        )


def verify_merged_labels(
    labels_path: Path, labels: Sequence[CalibrationLabel], benchmark: SkillBenchmark
) -> dict[str, Any] | None:
    """For calibrate: labels that are not all human must come with merge's summary, and the
    summary's labels sha256 and answers sha256 must be those of the file and the answers that
    are scored. Hand labels need no summary; one next to them is checked all the same.
    Returns the summary, or None when there is none."""
    path = summary_path(labels_path)
    hybrid = labels_provenance(labels)["kind"] != "human"
    if not path.is_file():
        if hybrid:
            raise ValueError(
                f"labels with model or adjudicated decisions need merge's summary {path.name}"
            )
        return None
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read the labels summary {path.name}: {exc}") from exc
    if not isinstance(summary, dict):
        raise ValueError(f"the labels summary {path.name} is not a JSON object")
    if summary.get("labels_sha256") != text_sha256(labels_path):
        raise ValueError("the labels file is not the one merge wrote (labels_sha256 differs)")
    if summary.get("answers_sha256") != label_answers_sha256(labels):
        raise ValueError("the labels score other answers than merge recorded (answers_sha256)")
    if summary.get("dataset_sha256") != benchmark.dataset_sha256:
        raise ValueError("the labels were merged on another benchmark release")
    return summary


def item_key(answer: RunAnswer, rubric_id: str) -> str:
    """An opaque id for one rubric decision: it does not show the arm."""
    return _sha256(
        "\n".join((answer.prompt_id, answer.condition, answer.answer_sha256, rubric_id))
    )[:16]


def rubric_json(benchmark: SkillBenchmark) -> str:
    """The rubric exactly as the judge gets it (evaluate._run_arm and calibrate_judge)."""
    return json.dumps(
        [
            {"id": item.id, "text": item.text, "critical": item.critical}
            for item in benchmark.rubric
        ],
        ensure_ascii=False,
    )


def load_run(run_dir: Path, benchmark: SkillBenchmark) -> tuple[RunAnswer, ...]:
    """Every answer of a completed benchmark run of this exact release and skill."""
    try:
        report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
        lines = (run_dir / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read the benchmark run in {run_dir}: {exc}") from exc
    if report.get("report_type") != "benchmark":
        raise ValueError(f"{run_dir} is not a benchmark run")
    if report.get("dataset_sha256") != benchmark.dataset_sha256:
        raise ValueError("the run was made on another benchmark release (dataset_sha256 differs)")
    if report.get("skill") != benchmark.skill.name:
        raise ValueError(
            f"the run is for skill {report.get('skill')!r}, not {benchmark.skill.name!r}"
        )
    prompts = {prompt.id: prompt.text for prompt in benchmark.prompts}
    rubric_ids = {item.id for item in benchmark.rubric}
    answers: list[RunAnswer] = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("status") != "completed":
            raise ValueError(f"predictions.jsonl:{number} did not complete; every answer is needed")
        if row["prompt_id"] not in prompts:
            raise ValueError(
                f"predictions.jsonl:{number}: prompt {row['prompt_id']} not in release"
            )
        for condition in CONDITIONS:
            arm = row["arms"][condition]
            if _sha256(arm["answer"]) != arm["answer_sha256"]:
                raise ValueError(f"predictions.jsonl:{number}: {condition} answer hash differs")
            judge = {score["rubric_id"]: bool(score["passed"]) for score in arm["scores"]}
            if set(judge) != rubric_ids:
                raise ValueError(f"predictions.jsonl:{number}: {condition} judge rubric ids differ")
            answers.append(
                RunAnswer(
                    row["prompt_id"],
                    prompts[row["prompt_id"]],
                    condition,
                    arm["answer"],
                    arm["answer_sha256"],
                    judge,
                )
            )
    if not answers:
        raise ValueError(f"{run_dir}/predictions.jsonl has no answers")
    return tuple(answers)


def labeler_config(role: ModelRole = LABELER) -> ModelConfig:
    """models.yaml's config plus the `labeler` role, for the gateway of a labelling run."""
    base = load_config()
    return base.model_copy(update={"roles": {**base.roles, LABEL_ROLE: role}})


def check_labeler_role(config: ModelConfig) -> str:
    """The labeller's model: refused when it is an Anthropic model (the judge's family) or when
    the role has fallbacks (every label must come from one model)."""
    role = config.role(LABEL_ROLE)
    if "anthropic" in role.model.lower() or "claude" in role.model.lower():
        raise ValueError(f"the labeller must not be an Anthropic model: {role.model}")
    if role.fallbacks:
        raise ValueError("the labeller must have no fallbacks: labels come from one model")
    return role.model


def check_answered_by(trace: CallTrace, model: str, *, live: bool) -> None:
    """A live label counts only when the role's own model answered it."""
    if live and (trace.model != model or trace.fallback != 0):
        raise ValueError(f"a label was answered by {trace.model} (fallback {trace.fallback})")


async def label_answers(
    benchmark: SkillBenchmark,
    answers: Sequence[RunAnswer],
    *,
    live: bool,
    ledger: CallLedger,
    concurrency: int = 1,
) -> list[dict[str, Any]]:
    """One labeller call per answer; a row per answer, failed calls included."""
    if concurrency < 1:
        raise ValueError("concurrency must be at least 1")
    backend = os.environ.get(BACKEND_ENV, "litellm").strip().lower()
    if live == (backend == "fake"):
        raise RuntimeError(
            f"live labelling needs a real backend; a smoke run needs {BACKEND_ENV}=fake"
        )
    check_max_cost(ledger.max_cost_usd, live=live)
    model = check_labeler_role(labeler_config())
    rubric = rubric_json(benchmark)
    expected = {item.id for item in benchmark.rubric}

    async def label(answer: RunAnswer) -> tuple[JudgeResult, CallTrace]:
        result, trace = await ledger.complete(
            "label",
            JUDGE_PROMPT,
            {"request": answer.prompt, "answer": answer.answer, "rubric": rubric},
            JudgeResult,
            model_role=LABEL_ROLE,
        )
        actual = {score.rubric_id for score in result.scores}
        if actual != expected:
            raise ValueError(f"labeller rubric ids differ for {answer.prompt_id}")
        check_answered_by(trace, model, live=live)
        return result, trace

    with ledger.capped():
        outcomes = await run_all(answers, label, concurrency=concurrency)
    rows: list[dict[str, Any]] = []
    for outcome in outcomes:
        answer = outcome.item
        row: dict[str, Any] = {
            "prompt_id": answer.prompt_id,
            "condition": answer.condition,
            "answer_sha256": answer.answer_sha256,
        }
        if outcome.result is None:
            row |= {"status": "failed", "error": outcome.error,
                    "error_code": error_code_for(outcome.error)}  # fmt: skip
        else:
            result, trace = outcome.result
            row |= {
                "status": "completed",
                "model": trace.model,
                "fallback": trace.fallback,
                "labels": {score.rubric_id: score.passed for score in result.scores},
                "rationales": {score.rubric_id: score.rationale for score in result.scores},
            }
        rows.append(row)
    return rows


def _rows_by_answer(
    rows: Sequence[Mapping[str, Any]], answers: Sequence[RunAnswer]
) -> dict[tuple[str, str], Mapping[str, Any]]:
    by_answer = {(row["prompt_id"], row["condition"]): row for row in rows}
    for answer in answers:
        row = by_answer.get((answer.prompt_id, answer.condition))
        if row is not None and row["answer_sha256"] != answer.answer_sha256:
            raise ValueError(f"model labels are for another answer: {answer.prompt_id}")
    return by_answer


def disagreements(
    benchmark: SkillBenchmark, answers: Sequence[RunAnswer], rows: Sequence[Mapping[str, Any]]
) -> list[tuple[RunAnswer, str]]:
    """(answer, rubric id) where the model's label and the judge's score differ, in a fixed
    order that groups an answer's items but does not follow the arms."""
    by_answer = _rows_by_answer(rows, answers)
    found = []
    for answer in sorted(answers, key=lambda a: _sha256(a.answer_sha256 + a.condition)):
        row = by_answer.get((answer.prompt_id, answer.condition))
        if row is None or row["status"] != "completed":
            continue
        for item in benchmark.rubric:
            if row["labels"][item.id] != answer.judge[item.id]:
                found.append((answer, item.id))
    return found


def page_id(keys: Sequence[str]) -> str:
    return _sha256("\n".join(sorted(keys)))[:16]


_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy"
  content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AI-16 label adjudication</title>
<style>
  :root { color-scheme: light dark; --line: #8884; --accent: #2563eb; }
  body { font: 15px/1.5 system-ui, sans-serif; margin: 0; }
  header { position: sticky; top: 0; padding: 12px 24px; border-bottom: 1px solid var(--line);
    background: Canvas; z-index: 1; }
  h1 { font-size: 18px; margin: 0 0 4px; }
  header p { margin: 0 0 8px; max-width: 70ch; }
  .bar { display: flex; gap: 16px; align-items: center; }
  main { padding: 16px 24px 64px; max-width: 900px; }
  .card { border: 1px solid var(--line); border-radius: 8px; padding: 16px; margin: 0 0 20px; }
  .card.done { border-color: var(--accent); }
  .card h2 { font-size: 14px; margin: 0 0 8px; color: GrayText; }
  .label { font-weight: 600; margin: 12px 0 4px; }
  .text { white-space: pre-wrap; overflow-wrap: anywhere; }
  .answer { max-height: 28em; overflow: auto; border-left: 3px solid var(--line);
    padding-left: 12px; }
  .rubric { font-weight: 600; background: #8881; padding: 8px 12px; border-radius: 6px; }
  .choices { display: flex; gap: 12px; margin-top: 12px; }
  button { font: inherit; padding: 6px 18px; border-radius: 6px; border: 1px solid var(--line);
    background: ButtonFace; color: ButtonText; cursor: pointer; }
  button[aria-pressed="true"] { background: var(--accent); color: #fff;
    border-color: var(--accent); }
</style>
</head>
<body>
<header>
  <h1>AI-16 label adjudication</h1>
  <p>For each item, decide whether the answer clearly satisfies the rubric item as written: true
  only when it clearly does, false otherwise. Do not infer missing content. Click a chosen button
  again to undo it. Decisions are kept in this browser until you export them.</p>
  <div class="bar"><span id="progress" aria-live="polite"></span>
  <button id="export" type="button">Export decisions (JSON)</button></div>
</header>
<main id="cards"></main>
<script type="application/json" id="data">__DATA__</script>
<script>
"use strict";
const data = JSON.parse(document.getElementById("data").textContent);
const storeKey = "ai16-adjudication:" + data.page_id;
const keys = new Set(data.cards.map((card) => card.key));
let decisions = {};
try {
  decisions = JSON.parse(localStorage.getItem(storeKey) || "{}");
} catch (e) {
  decisions = {};
}
for (const key of Object.keys(decisions)) {
  if (!keys.has(key) || typeof decisions[key] !== "boolean") delete decisions[key];
}
const total = data.cards.length;
const progress = document.getElementById("progress");
const main = document.getElementById("cards");
const buttons = {};

function block(label, text, extra) {
  const head = document.createElement("div");
  head.className = "label";
  head.textContent = label;
  const body = document.createElement("div");
  body.className = "text " + extra;
  body.textContent = text;
  return [head, body];
}

function show(key) {
  const value = decisions[key];
  buttons[key].yes.setAttribute("aria-pressed", String(value === true));
  buttons[key].no.setAttribute("aria-pressed", String(value === false));
  document.getElementById("card-" + key).classList.toggle("done", typeof value === "boolean");
}

function count() {
  const decided = Object.keys(decisions).length;
  progress.textContent = decided + " of " + total + " decided";
  return decided;
}

function choose(key, value) {
  if (decisions[key] === value) delete decisions[key]; else decisions[key] = value;
  try { localStorage.setItem(storeKey, JSON.stringify(decisions)); } catch (e) { /* no storage */ }
  show(key);
  count();
}

data.cards.forEach((card, index) => {
  const section = document.createElement("section");
  section.className = "card";
  section.id = "card-" + card.key;
  const title = document.createElement("h2");
  title.textContent = "Item " + (index + 1) + " of " + total;
  section.append(title);
  section.append(...block("Request", card.prompt, ""));
  section.append(...block("Answer", card.answer, "answer"));
  section.append(...block("Rubric item", card.rubric, "rubric"));
  const choices = document.createElement("div");
  choices.className = "choices";
  const yes = document.createElement("button");
  yes.type = "button";
  yes.textContent = "True";
  yes.addEventListener("click", () => choose(card.key, true));
  const no = document.createElement("button");
  no.type = "button";
  no.textContent = "False";
  no.addEventListener("click", () => choose(card.key, false));
  choices.append(yes, no);
  section.append(choices);
  main.append(section);
  buttons[card.key] = { yes, no };
  show(card.key);
});
count();
if (!total) main.textContent = "Nothing to decide: the model and the judge agree on every item.";

document.getElementById("export").addEventListener("click", () => {
  const decided = count();
  const left = total - decided;
  if (left && !confirm(left + " items are still undecided. Export anyway?")) return;
  const payload = {
    format: data.format,
    page_id: data.page_id,
    exported: new Date().toISOString(),
    decided: decided,
    total: total,
    decisions: decisions,
  };
  const blob = new Blob([JSON.stringify(payload, null, 2) + "\\n"], { type: "application/json" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = "adjudication-decisions-" + data.page_id + ".json";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
});
</script>
</body>
</html>
"""


def render_disagreements(benchmark: SkillBenchmark, found: Sequence[tuple[RunAnswer, str]]) -> str:
    """The adjudication page: request, answer and rubric item per card; no verdict, no arm."""
    rubric = {item.id: item.text for item in benchmark.rubric}
    cards = [
        Card(item_key(answer, rubric_id), answer.prompt, answer.answer, rubric[rubric_id])
        for answer, rubric_id in found
    ]
    data = {
        "format": DECISIONS_FORMAT,
        "page_id": page_id([card.key for card in cards]),
        "cards": [card.__dict__ for card in cards],
    }
    # "<" escaped, so no text can close the data block (e.g. "</script>") or open a comment.
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return _PAGE.replace("__DATA__", payload)


def merge_labels(
    benchmark: SkillBenchmark,
    answers: Sequence[RunAnswer],
    rows: Sequence[Mapping[str, Any]],
    decisions: Mapping[str, Any] | None,
    adjudicator: str,
) -> tuple[list[CalibrationLabel], dict[str, Any]]:
    """Calibration labels: the agreed label ("model"), or the person's decision where they
    differ ("human_adjudicated"). None of them is a human label."""
    if not adjudicator.strip():
        raise ValueError("--adjudicator must name the person who decided the disagreements")
    by_answer = _rows_by_answer(rows, answers)
    missing = [a for a in answers if by_answer.get((a.prompt_id, a.condition), {}).get("status")
               != "completed"]  # fmt: skip
    if missing:
        raise ValueError(f"{len(missing)} answers have no model labels; label them first")
    models = {row["model"] for row in by_answer.values() if row["status"] == "completed"}
    if len(models) != 1:
        raise ValueError(f"model labels come from more than one model: {sorted(map(str, models))}")
    (model,) = models

    found = disagreements(benchmark, answers, rows)
    keys = {item_key(answer, rubric_id) for answer, rubric_id in found}
    chosen: Mapping[str, Any] = {}
    if found:
        if decisions is None:
            raise ValueError(f"{len(found)} disagreements need the exported decisions file")
        if decisions.get("format") != DECISIONS_FORMAT:
            raise ValueError("the decisions file is not an AI-16 adjudication export")
        if decisions.get("page_id") != page_id(sorted(keys)):
            raise ValueError("the decisions were exported from another disagreements page")
        chosen = decisions.get("decisions") or {}
        unknown = set(chosen) - keys
        undecided = keys - set(chosen)
        if unknown:
            raise ValueError(f"{len(unknown)} decisions are for items not on the page")
        if undecided:
            raise ValueError(f"{len(undecided)} of {len(keys)} items are undecided; finish them")
        if any(not isinstance(value, bool) for value in chosen.values()):
            raise ValueError("every decision must be true or false")

    labels_source = f"model:{model} + human adjudication ({adjudicator.strip()})"
    labels: list[CalibrationLabel] = []
    for answer in answers:
        model_labels = by_answer[(answer.prompt_id, answer.condition)]["labels"]
        scores: dict[str, bool] = {}
        human: list[str] = []
        provenance: dict[str, LabelProvenance] = {}
        for item in benchmark.rubric:
            key = item_key(answer, item.id)
            if key in keys:
                scores[item.id] = chosen[key]
                human.append(item.id)
                provenance[item.id] = "human_adjudicated"
            else:
                scores[item.id] = model_labels[item.id]
                provenance[item.id] = "model"
        labels.append(
            CalibrationLabel(
                prompt_id=answer.prompt_id,
                prompt=answer.prompt,
                condition=answer.condition,
                answer=answer.answer,
                rubric_scores=scores,
                reviewer=labels_source,
                labels_source=labels_source,
                human_decided=tuple(human),
                provenance=provenance,
            )
        )
    decisions_total = len(labels) * len(benchmark.rubric)
    summary = {
        "labels_source": labels_source,
        "model": model,
        "answers": len(labels),
        "rubric_decisions": decisions_total,
        "human_decided": len(found),
        "model_judge_agreed": decisions_total - len(found),
        "labels_provenance": labels_provenance(labels),
        "answers_sha256": run_answers_sha256(answers),
    }
    return labels, summary


# ------------------------------------------------------------------ CLI


def _label(args: argparse.Namespace) -> int:
    check_max_cost(args.max_cost, live=args.live)
    benchmark = load_skill(args.release, args.skill)
    answers = load_run(args.run, benchmark)
    report = json.loads((args.run / "report.json").read_text(encoding="utf-8"))
    if args.live and not report.get("live"):
        print("refusing to label a fake run's answers with live calls", file=sys.stderr)
        return 2
    model = check_labeler_role(labeler_config())
    if args.live:
        load_dotenv(AI_ROOT / ".env", override=False)
        key = key_env_for(model)
        if key and not os.environ.get(key):
            print(f"--live needs {key} for {model} (env var or ai/.env)", file=sys.stderr)
            return 2
    out = args.out or RUNS_DIR / (datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + "-cross-labels")
    out.mkdir(parents=True, exist_ok=False)
    print(
        f"Labelling {len(answers)} answers with {model}: {len(answers)} calls. "
        f"Spend cap: {'none' if args.max_cost is None else f'${args.max_cost:.2f}'}."
    )
    ledger = CallLedger(args.max_cost)
    previous = None
    if args.live:  # the real gateway, with the labeller role (a fake one is installed by tests)
        from core.llm.litellm_gateway import LiteLLMGateway

        previous = set_gateway(LiteLLMGateway(config=labeler_config()))
    try:
        with track_usage() as usage:
            rows = asyncio.run(
                label_answers(
                    benchmark, answers, live=args.live, ledger=ledger, concurrency=args.concurrency
                )
            )
    finally:
        if args.live:
            set_gateway(previous)
    found = disagreements(benchmark, answers, rows)
    labelled = sum(row["status"] == "completed" for row in rows)
    with (out / MODEL_LABELS).open("x", encoding="utf-8", newline="\n") as file:
        for row in rows:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
    label_report = {
        "report_type": "cross_labels",
        "status": "completed" if labelled == len(rows) else "completed_with_errors",
        "created": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "live": args.live,
        "dataset": benchmark.dataset,
        "dataset_version": benchmark.version,
        "dataset_sha256": benchmark.dataset_sha256,
        "skill": benchmark.skill.name,
        "run_predictions_sha256": text_sha256(args.run / "predictions.jsonl"),
        "labeler": {
            "role": LABEL_ROLE,
            "model": model,
            "reasoning_effort": LABELER.reasoning_effort,
            "prompt": JUDGE_PROMPT,
            "prompt_version": load_prompt(JUDGE_PROMPT).version,
        },
        "answers": len(rows),
        "labelled": labelled,
        "rubric_decisions": labelled * len(benchmark.rubric),
        "disagreements": len(found),
        "usage": {
            "calls": usage.calls,
            "errors": usage.errors,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cost_usd": round(usage.cost_usd, 4),
        },
        "spend": ledger.spend(),
        "models_answered": ledger.models_answered(),
    }
    with (out / LABEL_REPORT).open("x", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(label_report, indent=2, ensure_ascii=False) + "\n")
    with (out / DISAGREEMENTS).open("x", encoding="utf-8", newline="\n") as file:
        file.write(render_disagreements(benchmark, found))
    spent = ledger.spend()
    print(
        f"spend: ${spent['spent_usd']:.4f} of ${args.max_cost or 0:.2f}"
        + (f"; STOPPED: {spent['stop_reason']}" if spent["stopped_at_cap"] else "")
    )
    print(
        f"labelled {labelled}/{len(rows)} answers; {len(found)} disagreements with the judge "
        f"out of {labelled * len(benchmark.rubric)} rubric decisions"
    )
    print(f"written to {out} (open {DISAGREEMENTS} in a browser, not in VS Code)")
    return 0 if labelled == len(rows) else 1


def _merge(args: argparse.Namespace) -> int:
    benchmark = load_skill(args.release, args.skill)
    answers = load_run(args.run, benchmark)
    report = json.loads((args.labels_dir / LABEL_REPORT).read_text(encoding="utf-8"))
    check_label_report(report)
    if report.get("run_predictions_sha256") != text_sha256(args.run / "predictions.jsonl"):
        raise ValueError("the model labels were made on another run's predictions")
    rows = [
        json.loads(line)
        for line in (args.labels_dir / MODEL_LABELS).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    decisions = (
        None if args.decisions is None else json.loads(args.decisions.read_text(encoding="utf-8"))
    )
    labels, summary = merge_labels(benchmark, answers, rows, decisions, args.adjudicator)
    out = args.out or args.labels_dir / CALIBRATION_LABELS
    with out.open("x", encoding="utf-8", newline="\n") as file:
        for label in labels:
            file.write(label.model_dump_json() + "\n")
    written = load_calibration(out)  # as calibrate reads it
    validate_calibration_labels(benchmark, written)
    if label_answers_sha256(written) != summary["answers_sha256"]:
        raise ValueError("the written labels do not carry the run's exact answers")
    summary |= {
        "created": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "labels_sha256": text_sha256(out),
        "model_labels_sha256": text_sha256(args.labels_dir / MODEL_LABELS),
        "decisions_sha256": None if args.decisions is None else text_sha256(args.decisions),
        "run_predictions_sha256": report["run_predictions_sha256"],
        "dataset_sha256": benchmark.dataset_sha256,
    }
    with summary_path(out).open("x", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    print(
        f"wrote {summary['answers']} labels ({summary['rubric_decisions']} rubric decisions, "
        f"{summary['human_decided']} decided by a person) to {out}"
    )
    print(f"labels_source: {summary['labels_source']}")
    print("these labels are not human labels: a calibration on them cannot pass")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evaluation.harness.cross_labels")
    commands = parser.add_subparsers(dest="command", required=True)

    label = commands.add_parser("label", help="label a run's answers with the second model")
    label.add_argument("--run", type=Path, required=True, help="benchmark run directory")
    label.add_argument("--release", type=Path, required=True)
    label.add_argument("--skill", required=True)
    label.add_argument("--concurrency", type=int, default=1)
    label.add_argument("--live", action="store_true", help="make real model calls (costs money)")
    label.add_argument("--max-cost", type=float, help="USD spend cap, required with --live")
    label.add_argument("--out", type=Path)

    merge = commands.add_parser("merge", help="write calibration labels from labels + decisions")
    merge.add_argument("--run", type=Path, required=True, help="benchmark run directory")
    merge.add_argument("--release", type=Path, required=True)
    merge.add_argument("--skill", required=True)
    merge.add_argument("--labels-dir", type=Path, required=True, help="the label step's output")
    merge.add_argument("--decisions", type=Path, help="exported decisions JSON")
    merge.add_argument("--adjudicator", required=True, help="who decided the disagreements")
    merge.add_argument("--out", type=Path)

    args = parser.parse_args(argv)
    try:
        return _label(args) if args.command == "label" else _merge(args)
    except (OSError, ValueError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
