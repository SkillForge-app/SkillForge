"""Classify seed requests against AI-14 trigger descriptions (AI-17)."""

import hashlib
import json
import os
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from core.llm import complete, load_prompt, track_usage
from core.llm.gateway import BACKEND_ENV
from evaluation.benchmarks.dataset import PromptRecord, SkillRecord
from evaluation.common import live_guard, model_for, run_all
from evaluation.harness.evaluate import error_code_for
from evaluation.trigger.data import TriggerProfile, TriggerRelease

PROMPT_ID = "evaluation/trigger"


class TriggerDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    should_load: bool


@dataclass(frozen=True)
class TriggerCase:
    skill: SkillRecord
    profile: TriggerProfile
    prompt: PromptRecord

    @property
    def expected(self) -> bool:
        return self.prompt.kind == "test"


@dataclass
class TriggerOutcome:
    case: TriggerCase
    result: TriggerDecision | None
    error: str | None
    latency_ms: float


def build_cases(release: TriggerRelease, profiles: Sequence[TriggerProfile]) -> list[TriggerCase]:
    by_pair: dict[tuple[str, str], TriggerProfile] = {
        (profile.skill, profile.target): profile for profile in profiles
    }
    skills = {skill.name: skill for skill in release.skills}
    cases: list[TriggerCase] = []
    for skill in release.skills:
        prompts = [prompt for prompt in release.prompts if prompt.skill == skill.name]
        if not any(p.kind == "test" for p in prompts) or not any(
            p.kind == "should_not_trigger" for p in prompts
        ):
            raise ValueError(f"skill {skill.name} needs positive and negative trigger prompts")
        for target in skill.targets:
            profile = by_pair.get((skill.name, target))
            if profile is None:
                raise ValueError(f"missing trigger description for {skill.name}/{target}")
            cases.extend(TriggerCase(skills[skill.name], profile, prompt) for prompt in prompts)
    return cases


async def _classify(case: TriggerCase) -> TriggerDecision:
    return await complete(
        PROMPT_ID,
        {
            "target": case.profile.target,
            "trigger_description": case.profile.description,
            "request": case.prompt.text,
        },
        TriggerDecision,
    )


def _metrics(rows: Sequence[TriggerOutcome]) -> dict[str, Any]:
    completed = 0
    tp = fn = tn = fp = near_miss_count = near_miss_fp = 0
    for row in rows:
        result = row.result
        if result is None:
            continue
        completed += 1
        if row.case.expected:
            if result.should_load:
                tp += 1
            else:
                fn += 1
        else:
            if result.should_load:
                fp += 1
            else:
                tn += 1
            if "near-miss" in row.case.prompt.tags:
                near_miss_count += 1
                near_miss_fp += int(result.should_load)

    def ratio(numerator: int, denominator: int) -> float | None:
        return numerator / denominator if denominator else None

    return {
        "n": len(rows),
        "completed": completed,
        "true_positive": tp,
        "false_negative": fn,
        "true_negative": tn,
        "false_positive": fp,
        "accuracy": ratio(tp + tn, completed),
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "specificity": ratio(tn, tn + fp),
        "near_miss_false_positive_rate": ratio(near_miss_fp, near_miss_count),
        "errors": dict(Counter(error_code_for(row.error) for row in rows if row.error)),
    }


@dataclass
class TriggerReport:
    report_type: str
    status: str
    created: str
    live: bool
    dataset: str
    dataset_version: str
    dataset_sha256: str
    trigger_prompt_version: int
    classifier_model: str
    profiles_sha256: str
    metrics: dict[str, Any]
    by_skill_target: dict[str, dict[str, Any]]
    usage: dict[str, Any]


def _profile_hash(profile: TriggerProfile) -> str:
    return hashlib.sha256(profile.description.encode("utf-8")).hexdigest()


async def run_evaluation(
    release: TriggerRelease,
    profiles: Sequence[TriggerProfile],
    profiles_sha: str,
    *,
    live: bool,
    concurrency: int = 2,
) -> tuple[TriggerReport, list[TriggerOutcome]]:
    if concurrency < 1:
        raise ValueError("concurrency must be at least 1")
    backend = os.environ.get(BACKEND_ENV, "litellm").strip().lower()
    if not live and backend != "fake":
        raise RuntimeError(
            f"refusing real model calls without live=True; set {BACKEND_ENV}=fake for a smoke run"
        )
    if live and backend == "fake":
        raise RuntimeError(f"live evaluation cannot use {BACKEND_ENV}=fake")
    if live:
        refused = live_guard(True, PROMPT_ID)
        if refused is not None:
            raise RuntimeError(f"live trigger evaluation refused (code {refused})")

    cases = build_cases(release, profiles)
    with track_usage() as usage:
        raw = await run_all(cases, _classify, concurrency=concurrency)
    outcomes = [
        TriggerOutcome(row.item, row.result, row.error, row.latency_ms) for row in raw
    ]
    grouped: dict[str, list[TriggerOutcome]] = {}
    for row in outcomes:
        key = f"{row.case.skill.name}/{row.case.profile.target}"
        grouped.setdefault(key, []).append(row)
    by_skill_target = {
        key: {"description_sha256": _profile_hash(rows[0].case.profile), **_metrics(rows)}
        for key, rows in sorted(grouped.items())
    }
    completed = sum(row.result is not None for row in outcomes)
    status = "completed" if completed == len(outcomes) else (
        "completed_with_errors" if completed else "failed"
    )
    report = TriggerReport(
        report_type="trigger_accuracy",
        status=status,
        created=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        live=live,
        dataset=release.dataset,
        dataset_version=release.version,
        dataset_sha256=release.dataset_sha256,
        trigger_prompt_version=load_prompt(PROMPT_ID).version,
        classifier_model=model_for(PROMPT_ID),
        profiles_sha256=profiles_sha,
        metrics=_metrics(outcomes),
        by_skill_target=by_skill_target,
        usage={
            "calls": usage.calls,
            "errors": usage.errors,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cost_usd": round(usage.cost_usd, 4),
        },
    )
    return report, outcomes


def render_markdown(report: TriggerReport) -> str:
    lines = [
        f"# AI-17 trigger accuracy, {report.created}",
        "",
        f"Status: {report.status}; mode: {'LIVE' if report.live else 'fake (not evidence)'}",
        f"Dataset: {report.dataset} {report.dataset_version} (`{report.dataset_sha256}`)",
        f"Classifier: `{report.classifier_model}`, prompt v{report.trigger_prompt_version}",
        f"Profiles SHA-256: `{report.profiles_sha256}`",
        "",
        "No pass/fail threshold is defined for this report.",
        "",
        (
            "| Skill / target | Accuracy | Precision | Recall | Specificity | "
            "Near-miss FPR | Completed / total |"
        ),
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for key, metrics in report.by_skill_target.items():
        lines.append(
            f"| {key} | {_percent(metrics['accuracy'])} | {_percent(metrics['precision'])} | "
            f"{_percent(metrics['recall'])} | {_percent(metrics['specificity'])} | "
            f"{_percent(metrics['near_miss_false_positive_rate'])} | "
            f"{metrics['completed']} / {metrics['n']} |"
        )
    lines += [
        "",
        f"Overall: {_percent(report.metrics['accuracy'])} accuracy; "
        f"{report.metrics['completed']} / {report.metrics['n']} decisions completed.",
        "",
        "Errors are excluded from confusion-matrix denominators and reported separately.",
    ]
    return "\n".join(lines) + "\n"


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def write_report(
    report: TriggerReport, outcomes: Sequence[TriggerOutcome], out: Path
) -> Path:
    """Write JSON, Markdown and id-only predictions without overwriting existing output."""
    out.mkdir(parents=True, exist_ok=False)
    payload = asdict(report)
    with (out / "report.json").open("x", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    with (out / "report.md").open("x", encoding="utf-8", newline="\n") as file:
        file.write(render_markdown(report))
    with (out / "predictions.jsonl").open("x", encoding="utf-8", newline="\n") as file:
        for row in outcomes:
            status = "failed" if row.result is None else "completed"
            code = error_code_for(row.error)
            data = {
                "record_type": "trigger_prediction",
                "status": status,
                "prompt_id": row.case.prompt.id,
                "skill": row.case.skill.name,
                "target": row.case.profile.target,
                "expected": row.case.expected,
                "should_load": row.result.should_load if row.result is not None else None,
                "error_code": code,
            }
            file.write(json.dumps(data, ensure_ascii=False) + "\n")
    return out
