"""The AI-16 judge-calibration report (`python -m evaluation.harness calibrate`): its fields, as
calibration.json holds them, and its Markdown. `calibrate` writes calibration.md with
`render_markdown`, and `evaluation.reproduce` checks that a tracked report's .md is what its
.json renders to (twins.py). Counts and settings only: no label, answer or rationale."""

from dataclasses import dataclass
from typing import Any

from evaluation.harness.evaluate import agreement_label, answered_by_text, spend_cap_text


@dataclass
class CalibrationReport:
    report_type: str
    status: str
    created: str
    dataset: str
    dataset_version: str
    dataset_sha256: str
    skill: str
    live: bool
    max_cost_usd: float | None
    provenance: dict[str, Any]
    human_labels_sha256: str
    # data.labels_provenance: "human" only when every decision is a person's own label
    labels_provenance: dict[str, Any]
    judge_prompt_version: int
    judge_model: str
    usage: dict[str, Any]
    spend: dict[str, Any]
    models_answered: dict[str, dict[str, int]]
    result: dict[str, Any]
    # "Judge-human agreement" only when labels_provenance is all human, else "Label agreement
    # (not all human)". None in reports written before 22 Dec 2026 (E21): it is then derived
    # from labels_provenance, the field it must always agree with.
    agreement_label: str | None = None


def metric_label(report: CalibrationReport) -> str:
    """The agreement metric's name; refuses a report whose agreement_label contradicts its
    labels_provenance (a hybrid label set must never read as judge-human agreement)."""
    label = agreement_label(report.labels_provenance["kind"])
    if report.agreement_label is not None and report.agreement_label != label:
        raise ValueError(
            f"agreement_label {report.agreement_label!r} does not match labels_provenance kind "
            f"{report.labels_provenance['kind']!r} (expected {label!r})"
        )
    return label


def render_markdown(report: CalibrationReport) -> str:
    result = report.result
    agreement = (
        "not measured"
        if result["agreement"] is None
        else f"{result['agreement']:.1%} ({result['matches']}/{result['n']} rubric decisions)"
    )
    kappa = "not measured" if result["cohen_kappa"] is None else f"{result['cohen_kappa']:.3f}"
    commit = report.provenance.get("code_commit") or "unknown"
    decisions = report.labels_provenance["decisions"]
    dirty = report.provenance.get("working_tree_dirty")
    lines = [
        f"# AI-16 judge calibration: {report.skill}",
        "",
        f"- Status: {report.status}",
        f"- Mode: {'live' if report.live else 'fake (does not count)'}",
        f"- Dataset: {report.dataset} {report.dataset_version}",
        f"- Dataset SHA-256: `{report.dataset_sha256}`",
        f"- Human labels SHA-256: `{report.human_labels_sha256}`",
        f"- Labels: {result['labels']} labelled answers (minimum {result['minimum_labels']})",
        f"- Label provenance: {report.labels_provenance['kind']} ({decisions['human']} human, "
        f"{decisions['model']} model, {decisions['human_adjudicated']} human-adjudicated "
        "decisions)",
        f"- Judge: `{report.judge_model}`, "
        f"prompt `evaluation/judge` v{report.judge_prompt_version}",
        f"- Code: `{commit}`" + ("" if dirty is None else f" (working tree dirty: {dirty})"),
        "",
        f"- {metric_label(report)}: {agreement}; gate "
        f"{'PASSED' if result['passed'] else 'NOT PASSED'} (threshold {result['threshold']:.0%})",
        f"- Reason: {result['reason'] or 'none'}",
        f"- Cohen's kappa (informational): {kappa}",
        f"- LLM usage: {report.usage['calls']} calls, ${report.usage['cost_usd']:.4f}",
        f"- Spend cap: {spend_cap_text(report.spend)}",
        f"- Answered by: {answered_by_text(report.models_answered)}",
        "",
        "Agreement is per rubric decision. Only labels that are all human can pass. Fake runs "
        "are smoke checks only; they do not satisfy AI-16.",
        "",
    ]
    return "\n".join(lines)
