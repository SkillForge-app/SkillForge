"""Compare two AI-16 benchmark reports for one skill on the same benchmark."""

import math
from collections.abc import Mapping
from typing import Any


class ReportComparisonError(ValueError):
    """The benchmark reports cannot be compared as a controlled pair."""


def _rate(report: Mapping[str, Any], arm: str, metric: str) -> float:
    try:
        value = report["metrics"][arm][metric]
    except (KeyError, TypeError) as exc:
        raise ReportComparisonError(f"report is missing metrics.{arm}.{metric}") from exc
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or not 0 <= value <= 1
    ):
        raise ReportComparisonError(f"metrics.{arm}.{metric} must be a finite rate from 0 to 1")
    return float(value)


def compare_reports(
    baseline: Mapping[str, Any],
    candidate: Mapping[str, Any],
    *,
    calibration: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Return score deltas only when the reports describe the same completed experiment.

    The result deliberately does not choose an improvement threshold. Judge calibration and
    live-run status are surfaced separately so smoke-test results cannot be mistaken for evidence.
    """
    identity_fields = (
        "report_type",
        "dataset",
        "dataset_version",
        "dataset_sha256",
        "skill",
        "review_status",
        "prompts",
        "models",
        "live",
    )
    for field in identity_fields:
        if baseline.get(field) != candidate.get(field):
            raise ReportComparisonError(f"reports differ in {field}")
    if baseline.get("report_type") != "benchmark":
        raise ReportComparisonError("reports must be AI-16 benchmark reports")
    if baseline.get("status") != "completed" or candidate.get("status") != "completed":
        raise ReportComparisonError("both reports must have status=completed")

    try:
        baseline_n = baseline["metrics"]["n"]
        candidate_n = candidate["metrics"]["n"]
        baseline_completed = baseline["metrics"]["completed"]
        candidate_completed = candidate["metrics"]["completed"]
    except (KeyError, TypeError) as exc:
        raise ReportComparisonError("reports are missing metrics.n or metrics.completed") from exc
    if (
        isinstance(baseline_n, bool)
        or not isinstance(baseline_n, int)
        or baseline_n < 1
        or isinstance(candidate_n, bool)
        or not isinstance(candidate_n, int)
        or isinstance(baseline_completed, bool)
        or not isinstance(baseline_completed, int)
        or isinstance(candidate_completed, bool)
        or not isinstance(candidate_completed, int)
        or baseline_n != candidate_n
        or baseline_completed != baseline_n
        or candidate_completed != candidate_n
    ):
        raise ReportComparisonError("reports must contain the same non-empty completed prompt set")
    if (
        not isinstance(baseline["models"], Mapping)
        or not isinstance(baseline["prompts"], Mapping)
        or not isinstance(baseline.get("skill_instructions_sha256"), str)
        or not isinstance(candidate.get("skill_instructions_sha256"), str)
    ):
        raise ReportComparisonError("reports are missing model or instruction identity")
    if baseline["skill_instructions_sha256"] == candidate["skill_instructions_sha256"]:
        raise ReportComparisonError("baseline and candidate instructions have the same hash")
    if calibration is not None and not isinstance(calibration, Mapping):
        raise ReportComparisonError("calibration report must be a JSON object")

    rates = {
        f"{arm}_{metric}": {
            "baseline": _rate(baseline, arm, metric),
            "candidate": _rate(candidate, arm, metric),
        }
        for arm in ("with_skill", "without_skill")
        for metric in ("pass_rate", "critical_pass_rate")
    }
    for values in rates.values():
        values["delta"] = values["candidate"] - values["baseline"]

    judge_model = baseline["models"].get("judge")
    evidence_ready = (
        baseline.get("live") is True
        and baseline.get("review_status") == "reviewed"
        and calibration is not None
        and isinstance(calibration, Mapping)
        and calibration.get("report_type") == "calibration"
        and calibration.get("status") == "passed"
        and calibration.get("live") is True
        and calibration.get("dataset") == baseline.get("dataset")
        and calibration.get("dataset_version") == baseline.get("dataset_version")
        and calibration.get("dataset_sha256") == baseline.get("dataset_sha256")
        and calibration.get("skill") == baseline.get("skill")
        and isinstance(judge_model, str)
        and calibration.get("judge_model") == judge_model
        and calibration.get("judge_prompt_version")
        == baseline["prompts"].get("evaluation/judge")
    )
    return {
        "report_type": "optimizer_comparison",
        "status": "evidence_ready" if evidence_ready else "raw_metrics_only",
        "dataset": baseline["dataset"],
        "dataset_version": baseline["dataset_version"],
        "dataset_sha256": baseline["dataset_sha256"],
        "skill": baseline["skill"],
        "prompt_count": baseline_n,
        "prompt_versions": baseline["prompts"],
        "models": baseline["models"],
        "baseline_instructions_sha256": baseline["skill_instructions_sha256"],
        "candidate_instructions_sha256": candidate["skill_instructions_sha256"],
        "judge_calibration": (
            calibration.get("status", "missing") if calibration is not None else "missing"
        ),
        "rates": rates,
        "interpretation": (
            "Live runs on a reviewed skill with calibrated judges."
            if evidence_ready
            else "Raw comparison only; this does not establish benchmark improvement."
        ),
    }
