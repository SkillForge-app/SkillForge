"""Compare two AI-16 benchmark reports for one skill on the same benchmark."""

import math
from collections.abc import Mapping
from typing import Any

MINIMUM_SKILL_EFFECT_DELTA = 0.04
MINIMUM_WITH_SKILL_PASS_RATE = 0.50
MINIMUM_SKILL_UPLIFT = 0.10
REQUIRED_PROMPT_COUNT = 8
MINIMUM_CALIBRATION_LABELS = 16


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


def _critical_outcomes(
    report: Mapping[str, Any], label: str
) -> dict[str, dict[str, dict[str, bool]]]:
    try:
        prompt_ids = report["prompt_ids"]
        by_prompt = report["metrics"]["critical_items_by_prompt"]
    except (KeyError, TypeError) as exc:
        raise ReportComparisonError(
            f"{label} report is missing prompt_ids or metrics.critical_items_by_prompt"
        ) from exc
    if (
        not isinstance(prompt_ids, list)
        or len(prompt_ids) != REQUIRED_PROMPT_COUNT
        or any(not isinstance(prompt_id, str) or not prompt_id for prompt_id in prompt_ids)
        or len(set(prompt_ids)) != len(prompt_ids)
    ):
        raise ReportComparisonError(
            f"{label} report must contain all {REQUIRED_PROMPT_COUNT} unique prompt ids"
        )
    prompt_limit = report.get("prompt_limit")
    if isinstance(prompt_limit, bool) or not isinstance(prompt_limit, int) or prompt_limit != 0:
        raise ReportComparisonError(f"{label} report must use --limit 0 (all prompts)")
    if not isinstance(by_prompt, Mapping) or set(by_prompt) != set(prompt_ids):
        raise ReportComparisonError(
            f"{label} report critical item results must match every prompt id"
        )

    expected_ids: set[str] | None = None
    normalized: dict[str, dict[str, dict[str, bool]]] = {}
    for prompt_id in prompt_ids:
        arms = by_prompt[prompt_id]
        if not isinstance(arms, Mapping) or set(arms) != {"with_skill", "without_skill"}:
            raise ReportComparisonError(
                f"{label} report is missing both arms for prompt {prompt_id}"
            )
        normalized_arms: dict[str, dict[str, bool]] = {}
        for arm in ("with_skill", "without_skill"):
            scores = arms[arm]
            if (
                not isinstance(scores, Mapping)
                or any(not isinstance(rubric_id, str) or not rubric_id for rubric_id in scores)
                or any(not isinstance(passed, bool) for passed in scores.values())
            ):
                raise ReportComparisonError(
                    f"{label} critical item scores are invalid for {prompt_id}/{arm}"
                )
            rubric_ids = set(scores)
            if expected_ids is None:
                expected_ids = rubric_ids
            elif rubric_ids != expected_ids:
                raise ReportComparisonError(
                    f"{label} critical rubric ids differ for {prompt_id}/{arm}"
                )
            normalized_arms[arm] = dict(scores)
        normalized[prompt_id] = normalized_arms

    if not expected_ids:
        raise ReportComparisonError(f"{label} report has no critical rubric items")
    return normalized


def _evidence_reasons(
    baseline: Mapping[str, Any],
    candidate: Mapping[str, Any],
    calibration: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    reasons: list[dict[str, Any]] = []
    if baseline.get("live") is not True or candidate.get("live") is not True:
        reasons.append({"code": "benchmark_runs_not_live"})
    if baseline.get("review_status") != "reviewed" or candidate.get("review_status") != "reviewed":
        reasons.append({"code": "skill_not_reviewed"})
    if calibration is None:
        reasons.append({"code": "calibration_missing"})
        return reasons
    if calibration.get("report_type") != "calibration" or calibration.get("status") != "passed":
        reasons.append({"code": "calibration_not_passed"})
    result = calibration.get("result")
    if not isinstance(result, Mapping):
        reasons.append({"code": "calibration_result_missing"})
    else:
        labels = result.get("labels")
        minimum_labels = result.get("minimum_labels")
        if (
            isinstance(labels, bool)
            or not isinstance(labels, int)
            or isinstance(minimum_labels, bool)
            or not isinstance(minimum_labels, int)
            or minimum_labels < MINIMUM_CALIBRATION_LABELS
            or labels < minimum_labels
        ):
            reasons.append(
                {
                    "code": "calibration_labels_insufficient",
                    "labels": labels,
                    "minimum_labels": max(MINIMUM_CALIBRATION_LABELS, minimum_labels)
                    if isinstance(minimum_labels, int) and not isinstance(minimum_labels, bool)
                    else MINIMUM_CALIBRATION_LABELS,
                }
            )
        agreement = result.get("agreement")
        threshold = result.get("threshold")
        if (
            result.get("passed") is not True
            or isinstance(agreement, bool)
            or not isinstance(agreement, (int, float))
            or not math.isfinite(agreement)
            or not 0 <= agreement <= 1
            or isinstance(threshold, bool)
            or not isinstance(threshold, (int, float))
            or not math.isfinite(threshold)
            or not 0 <= threshold <= 1
            or agreement < threshold
        ):
            reasons.append({"code": "calibration_result_not_passed"})
    usage = calibration.get("usage")
    errors = usage.get("errors") if isinstance(usage, Mapping) else None
    if isinstance(errors, bool) or not isinstance(errors, int) or errors != 0:
        reasons.append({"code": "calibration_calls_failed"})
    if calibration.get("live") is not True:
        reasons.append({"code": "calibration_not_live"})
    models = baseline.get("models")
    judge_model = models.get("judge") if isinstance(models, Mapping) else None
    if not isinstance(judge_model, str) or calibration.get("judge_model") != judge_model:
        reasons.append({"code": "calibration_identity_mismatch", "field": "judge_model"})
    prompts = baseline.get("prompts")
    judge_prompt = prompts.get("evaluation/judge") if isinstance(prompts, Mapping) else None
    if calibration.get("judge_prompt_version") != judge_prompt:
        reasons.append({"code": "calibration_identity_mismatch", "field": "judge_prompt_version"})
    return reasons


_EVIDENCE_REASON_CODES = {
    "benchmark_runs_not_live",
    "skill_not_reviewed",
    "calibration_missing",
    "calibration_not_passed",
    "calibration_result_missing",
    "calibration_labels_insufficient",
    "calibration_result_not_passed",
    "calibration_calls_failed",
    "calibration_not_live",
    "calibration_identity_mismatch",
}


def _meets_threshold(value: float, threshold: float) -> bool:
    return value >= threshold or math.isclose(value, threshold, abs_tol=1e-12)


def _benchmark_error_reasons(report: Mapping[str, Any], label: str) -> list[dict[str, Any]]:
    reasons: list[dict[str, Any]] = []
    metrics = report.get("metrics")
    errors = metrics.get("errors") if isinstance(metrics, Mapping) else None
    if (
        not isinstance(errors, Mapping)
        or any(
            isinstance(count, bool) or not isinstance(count, int) or count < 0
            for count in errors.values()
        )
        or any(count > 0 for count in errors.values())
    ):
        reasons.append({"code": "benchmark_errors", "run": label, "errors": errors})

    usage = report.get("usage")
    usage_errors = usage.get("errors") if isinstance(usage, Mapping) else None
    if (
        isinstance(usage_errors, bool)
        or not isinstance(usage_errors, int)
        or usage_errors != 0
    ):
        reasons.append({"code": "llm_call_errors", "run": label, "errors": usage_errors})
    return reasons


def publish_gate(
    report: Mapping[str, Any],
    *,
    calibration: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate a single candidate report for first publication without needing a baseline."""
    if calibration is not None and not isinstance(calibration, Mapping):
        raise ReportComparisonError("calibration report must be a JSON object")
    criteria_reasons = _benchmark_error_reasons(report, "candidate")
    candidate_with_skill_rate: float | None = None
    skill_uplift: float | None = None
    critical_items: list[dict[str, Any]] = []

    try:
        if report.get("report_type") != "benchmark":
            raise ReportComparisonError("report must be an AI-16 benchmark report")
        if report.get("status") != "completed":
            raise ReportComparisonError("benchmark report must have status=completed")
        metrics = report.get("metrics")
        if not isinstance(metrics, Mapping):
            raise ReportComparisonError("report is missing metrics")
        count = metrics.get("n")
        completed = metrics.get("completed")
        if (
            isinstance(count, bool)
            or not isinstance(count, int)
            or count != REQUIRED_PROMPT_COUNT
            or isinstance(completed, bool)
            or not isinstance(completed, int)
            or completed != REQUIRED_PROMPT_COUNT
        ):
            raise ReportComparisonError(
                f"report must contain {REQUIRED_PROMPT_COUNT} completed prompts"
            )
        prompt_limit = report.get("prompt_limit")
        if isinstance(prompt_limit, bool) or not isinstance(prompt_limit, int) or prompt_limit != 0:
            raise ReportComparisonError("report must use --limit 0 (all prompts)")
        if not isinstance(report.get("models"), Mapping) or not isinstance(
            report.get("prompts"), Mapping
        ):
            raise ReportComparisonError("report is missing model or prompt identity")
        if not isinstance(report.get("skill_instructions_sha256"), str):
            raise ReportComparisonError("report is missing skill instruction identity")

        outcomes = _critical_outcomes(report, "candidate")
        rubric_ids = set(next(iter(outcomes.values()))["with_skill"])
        for arm in ("with_skill", "without_skill"):
            total = len(outcomes) * len(rubric_ids)
            passed = sum(
                outcomes[prompt_id][arm][rubric_id]
                for prompt_id in outcomes
                for rubric_id in rubric_ids
            )
            declared_rate = _rate(report, arm, "critical_pass_rate")
            if not math.isclose(declared_rate, passed / total, abs_tol=1e-9):
                raise ReportComparisonError(
                    f"metrics.{arm}.critical_pass_rate does not match per-prompt results"
                )

        candidate_with_skill_rate = _rate(report, "with_skill", "pass_rate")
        without_skill_rate = _rate(report, "without_skill", "pass_rate")
        skill_uplift = candidate_with_skill_rate - without_skill_rate
        for rubric_id in sorted(rubric_ids):
            passed = sum(
                outcomes[prompt_id]["with_skill"][rubric_id] for prompt_id in outcomes
            )
            critical_items.append(
                {
                    "rubric_id": rubric_id,
                    "candidate_passed_prompts": passed,
                    "candidate_pass_rate": passed / REQUIRED_PROMPT_COUNT,
                    "candidate_meets_100_percent": passed == REQUIRED_PROMPT_COUNT,
                }
            )
    except ReportComparisonError as exc:
        criteria_reasons.append({"code": "benchmark_incomplete", "detail": str(exc)})

    if candidate_with_skill_rate is not None and not _meets_threshold(
        candidate_with_skill_rate, MINIMUM_WITH_SKILL_PASS_RATE
    ):
        criteria_reasons.append(
            {
                "code": "overall_pass_rate_below_threshold",
                "observed": candidate_with_skill_rate,
                "required": MINIMUM_WITH_SKILL_PASS_RATE,
            }
        )
    if skill_uplift is not None and not _meets_threshold(skill_uplift, MINIMUM_SKILL_UPLIFT):
        criteria_reasons.append(
            {
                "code": "skill_uplift_below_threshold",
                "observed": skill_uplift,
                "required": MINIMUM_SKILL_UPLIFT,
            }
        )
    for item in critical_items:
        if not item["candidate_meets_100_percent"]:
            criteria_reasons.append(
                {
                    "code": "critical_item_below_100_percent",
                    "rubric_id": item["rubric_id"],
                    "candidate_passed_prompts": item["candidate_passed_prompts"],
                    "required_prompts": REQUIRED_PROMPT_COUNT,
                }
            )

    evidence_reasons = _evidence_reasons(report, report, calibration)
    criteria_passed = not criteria_reasons
    if not criteria_passed:
        status = "baseline_retained"
    elif evidence_reasons:
        status = "evidence_pending"
    else:
        status = "candidate_eligible"
    return {
        "report_type": "optimizer_publish_gate",
        "status": status,
        "reasons": [*criteria_reasons, *evidence_reasons],
        "evidence_ready": not evidence_reasons,
        "criteria": {
            "minimum_with_skill_pass_rate": MINIMUM_WITH_SKILL_PASS_RATE,
            "candidate_with_skill_pass_rate": candidate_with_skill_rate,
            "minimum_skill_uplift": MINIMUM_SKILL_UPLIFT,
            "candidate_skill_uplift": skill_uplift,
            "passed": criteria_passed,
            "critical_items": critical_items,
        },
    }


def _blocked_comparison(
    baseline: Mapping[str, Any],
    candidate: Mapping[str, Any],
    calibration: Mapping[str, Any] | None,
) -> dict[str, Any]:
    reasons = [
        *_benchmark_error_reasons(baseline, "baseline"),
        *_benchmark_error_reasons(candidate, "candidate"),
    ]
    for label, report in (("baseline", baseline), ("candidate", candidate)):
        if report.get("status") != "completed":
            reasons.append(
                {"code": "benchmark_incomplete", "run": label, "status": report.get("status")}
            )
    evidence_reasons = _evidence_reasons(baseline, candidate, calibration)
    baseline_metrics = baseline.get("metrics")
    prompt_count = baseline_metrics.get("n", 0) if isinstance(baseline_metrics, Mapping) else 0
    return {
        "report_type": "optimizer_comparison",
        "status": "baseline_retained",
        "reasons": [*reasons, *evidence_reasons],
        "evidence_ready": not evidence_reasons,
        "criteria": {
            "minimum_with_skill_pass_rate": MINIMUM_WITH_SKILL_PASS_RATE,
            "candidate_with_skill_pass_rate": None,
            "minimum_skill_uplift": MINIMUM_SKILL_UPLIFT,
            "candidate_skill_uplift": None,
            "minimum_skill_effect_delta": MINIMUM_SKILL_EFFECT_DELTA,
            "skill_effect_delta": None,
            "passed": False,
            "critical_items": [],
        },
        "dataset": baseline["dataset"],
        "dataset_version": baseline["dataset_version"],
        "dataset_sha256": baseline["dataset_sha256"],
        "skill": baseline["skill"],
        "prompt_count": (
            prompt_count
            if isinstance(prompt_count, int) and not isinstance(prompt_count, bool)
            else 0
        ),
        "prompt_ids": baseline["prompt_ids"],
        "prompt_versions": baseline["prompts"],
        "models": baseline["models"],
        "baseline_instructions_sha256": baseline["skill_instructions_sha256"],
        "candidate_instructions_sha256": candidate["skill_instructions_sha256"],
        "judge_calibration": calibration.get("status", "missing")
        if isinstance(calibration, Mapping)
        else "missing",
        "rates": {},
        "interpretation": "The benchmark report was incomplete or had errors; promotion was blocked.",
    }


def compare_reports(
    baseline: Mapping[str, Any],
    candidate: Mapping[str, Any],
    *,
    calibration: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Apply the AI-23 improvement and critical-item gates to a complete AI-16 report pair."""
    identity_fields = (
        "report_type",
        "dataset",
        "dataset_version",
        "dataset_sha256",
        "skill",
        "review_status",
        "prompts",
        "prompt_ids",
        "models",
        "live",
    )
    for field in identity_fields:
        if baseline.get(field) != candidate.get(field):
            raise ReportComparisonError(f"reports differ in {field}")
    if baseline.get("report_type") != "benchmark":
        raise ReportComparisonError("reports must be AI-16 benchmark reports")
    if calibration is not None and not isinstance(calibration, Mapping):
        raise ReportComparisonError("calibration report must be a JSON object")
    if baseline.get("status") != "completed" or candidate.get("status") != "completed":
        return _blocked_comparison(baseline, candidate, calibration)

    baseline_error_reasons = _benchmark_error_reasons(baseline, "baseline")
    candidate_gate = publish_gate(candidate, calibration=calibration)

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
        or baseline_n != REQUIRED_PROMPT_COUNT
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
        raise ReportComparisonError(
            f"reports must contain the same {REQUIRED_PROMPT_COUNT} completed prompts"
        )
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

    baseline_critical = _critical_outcomes(baseline, "baseline")
    candidate_critical = _critical_outcomes(candidate, "candidate")
    if set(baseline_critical) != set(candidate_critical):
        raise ReportComparisonError("reports differ in prompt ids for critical item results")
    baseline_rubric_ids = set(next(iter(baseline_critical.values()))["with_skill"])
    candidate_rubric_ids = set(next(iter(candidate_critical.values()))["with_skill"])
    if baseline_rubric_ids != candidate_rubric_ids:
        raise ReportComparisonError("reports differ in critical rubric ids")
    for report, outcomes, label in (
        (baseline, baseline_critical, "baseline"),
        (candidate, candidate_critical, "candidate"),
    ):
        for arm in ("with_skill", "without_skill"):
            total = len(outcomes) * len(baseline_rubric_ids)
            passed = sum(
                outcomes[prompt_id][arm][rubric_id]
                for prompt_id in outcomes
                for rubric_id in baseline_rubric_ids
            )
            declared_rate = _rate(report, arm, "critical_pass_rate")
            if not math.isclose(declared_rate, passed / total, abs_tol=1e-9):
                raise ReportComparisonError(
                    f"{label} metrics.{arm}.critical_pass_rate does not match per-prompt results"
                )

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

    skill_effect_delta = (
        rates["with_skill_pass_rate"]["delta"] - rates["without_skill_pass_rate"]["delta"]
    )
    candidate_with_skill_rate = candidate_gate["criteria"]["candidate_with_skill_pass_rate"]
    skill_uplift = candidate_gate["criteria"]["candidate_skill_uplift"]
    critical_items = []
    for rubric_id in sorted(baseline_rubric_ids):
        baseline_passed = sum(
            baseline_critical[prompt_id]["with_skill"][rubric_id] for prompt_id in baseline_critical
        )
        candidate_passed = sum(
            candidate_critical[prompt_id]["with_skill"][rubric_id]
            for prompt_id in candidate_critical
        )
        critical_items.append(
            {
                "rubric_id": rubric_id,
                "baseline_passed_prompts": baseline_passed,
                "candidate_passed_prompts": candidate_passed,
                "delta_passed_prompts": candidate_passed - baseline_passed,
                "candidate_pass_rate": candidate_passed / REQUIRED_PROMPT_COUNT,
                "candidate_meets_100_percent": candidate_passed == REQUIRED_PROMPT_COUNT,
                "non_regressed": candidate_passed >= baseline_passed,
            }
        )

    reasons = [
        reason
        for reason in candidate_gate["reasons"]
        if reason["code"] not in _EVIDENCE_REASON_CODES
    ]
    reasons.extend(baseline_error_reasons)
    if not _meets_threshold(skill_effect_delta, MINIMUM_SKILL_EFFECT_DELTA):
        reasons.append(
            {
                "code": "skill_effect_below_threshold",
                "observed": skill_effect_delta,
                "required": MINIMUM_SKILL_EFFECT_DELTA,
            }
        )
    for item in critical_items:
        if not item["non_regressed"]:
            reasons.append(
                {
                    "code": "critical_item_regressed",
                    "rubric_id": item["rubric_id"],
                    "baseline_passed_prompts": item["baseline_passed_prompts"],
                    "candidate_passed_prompts": item["candidate_passed_prompts"],
                }
            )
    criteria_passed = not reasons
    evidence_reasons = _evidence_reasons(baseline, candidate, calibration)
    all_reasons = [*reasons, *evidence_reasons]
    if not criteria_passed:
        status = "baseline_retained"
    elif evidence_reasons:
        status = "evidence_pending"
    else:
        status = "candidate_eligible"

    return {
        "report_type": "optimizer_comparison",
        "status": status,
        "reasons": all_reasons,
        "evidence_ready": not evidence_reasons,
        "criteria": {
            "minimum_with_skill_pass_rate": MINIMUM_WITH_SKILL_PASS_RATE,
            "candidate_with_skill_pass_rate": candidate_with_skill_rate,
            "minimum_skill_uplift": MINIMUM_SKILL_UPLIFT,
            "candidate_skill_uplift": skill_uplift,
            "minimum_skill_effect_delta": MINIMUM_SKILL_EFFECT_DELTA,
            "skill_effect_delta": skill_effect_delta,
            "passed": criteria_passed,
            "critical_items": critical_items,
        },
        "dataset": baseline["dataset"],
        "dataset_version": baseline["dataset_version"],
        "dataset_sha256": baseline["dataset_sha256"],
        "skill": baseline["skill"],
        "prompt_count": baseline_n,
        "prompt_ids": baseline["prompt_ids"],
        "prompt_versions": baseline["prompts"],
        "models": baseline["models"],
        "baseline_instructions_sha256": baseline["skill_instructions_sha256"],
        "candidate_instructions_sha256": candidate["skill_instructions_sha256"],
        "judge_calibration": (
            calibration.get("status", "missing") if calibration is not None else "missing"
        ),
        "rates": rates,
        "interpretation": {
            "baseline_retained": "The candidate failed the improvement or critical-item gate.",
            "evidence_pending": (
                "The measured criteria pass, but required live/calibration evidence is missing."
            ),
            "candidate_eligible": "The candidate passed the measured criteria and evidence gates.",
        }[status],
    }
