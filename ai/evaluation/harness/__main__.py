"""AI-16 paired benchmark and judge-calibration commands.

python -m evaluation.harness run --release <release-dir> --skill <name> --instructions <file> \
  --max-cost 2.00 --live
python -m evaluation.harness calibrate --release <release-dir> --skill <name> \
  --labels <jsonl> --max-cost 1.00 --live
python -m evaluation.harness publish-gate --report <report.json> \
  --calibration <calibration.json> [--results <the run's predictions.jsonl>]
python -m evaluation.harness compare --baseline <report.json> --candidate <report.json> \
  --calibration <calibration.json> [--baseline-results <jsonl> --candidate-results <jsonl>]

The gates recompute every rate from the per-prompt results: a report's
metrics.rubric_items_by_prompt or, for a report made before that field, the run's
predictions.jsonl (or its tracked id-only copy) given with --results / --*-results.

--max-cost (USD) is required with --live: the run stops before the next model call that would
pass it, and the report records the cap, the spend and the model that answered each call.
"""

import argparse
import asyncio
import hashlib
import json
import sys
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.llm import load_prompt, track_usage
from evaluation.common import AI_ROOT, git_provenance, model_for, text_sha256
from evaluation.harness.calibration_report import CalibrationReport
from evaluation.harness.calibration_report import render_markdown as render_calibration_md
from evaluation.harness.comparison import (
    ReportComparisonError,
    compare_reports,
    load_prompt_results,
    publish_gate,
)
from evaluation.harness.cross_labels import verify_merged_labels
from evaluation.harness.data import labels_provenance, load_calibration, load_skill
from evaluation.harness.evaluate import (
    agreement_label,
    calibrate_judge,
    calibration_status,
    run_benchmark,
    spend_cap_text,
    validate_calibration_labels,
    write_report,
)
from evaluation.harness.ledger import CallLedger, check_max_cost

RUNS_DIR = AI_ROOT / "evaluation" / "harness" / "runs"
MAX_COST_HELP = (
    "USD spend cap, required with --live: the run stops before the next model call that would "
    "pass it (the first calls, and one costlier than any before, can overrun it by the calls in "
    "flight)"
)


def _reserve_output_dir(requested: Path | None, *, suffix: str = "") -> Path:
    if requested is None:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        requested = RUNS_DIR / f"{stamp}{suffix}"
    requested.mkdir(parents=True, exist_ok=False)
    return requested


def _run(args: argparse.Namespace) -> int:
    if args.limit < 0:
        print("--limit must be zero (all prompts) or a positive integer", file=sys.stderr)
        return 2
    try:
        check_max_cost(args.max_cost, live=args.live)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    benchmark = load_skill(args.release, args.skill)
    if args.limit:
        benchmark = replace(benchmark, prompts=benchmark.prompts[: args.limit])
    try:
        instructions = args.instructions.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"cannot read compiled skill instructions: {exc}", file=sys.stderr)
        return 2
    out = _reserve_output_dir(args.out)
    cap_label = "uncapped" if args.max_cost is None else f"${args.max_cost:.2f}"
    print(
        f"Starting {len(benchmark.prompts)} prompts: "
        f"{2 * len(benchmark.prompts)} answers and up to "
        f"{2 * len(benchmark.prompts)} judge calls; spend cap {cap_label}."
    )
    report, results = asyncio.run(
        run_benchmark(
            benchmark,
            instructions,
            live=args.live,
            concurrency=args.concurrency,
            prompt_limit=args.limit,
            max_cost_usd=args.max_cost,
        )
    )
    write_report(report, results, out, reserved=True)
    print(f"spend cap: {spend_cap_text(report.spend)}")
    print(f"report and answers written to {out}")
    print("judge-human agreement is pending calibration against reviewed human labels")
    return 0 if report.metrics["completed"] == report.metrics["n"] else 1


def _calibrate(args: argparse.Namespace) -> int:
    try:
        check_max_cost(args.max_cost, live=args.live)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    benchmark = load_skill(args.release, args.skill)
    labels = load_calibration(args.labels)
    try:
        validate_calibration_labels(benchmark, labels)
        # merged (model + adjudicated) labels: the file and answers merge recorded, or refuse
        verify_merged_labels(args.labels, labels, benchmark)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    label_provenance = labels_provenance(labels)
    provenance = git_provenance()
    out = _reserve_output_dir(args.out, suffix="-calibration")
    ledger = CallLedger(args.max_cost)
    with track_usage() as usage:
        result, rows = asyncio.run(
            calibrate_judge(
                benchmark, labels, live=args.live, concurrency=args.concurrency, ledger=ledger
            )
        )
    status = calibration_status(result, label_provenance["kind"])
    result_data = asdict(result)
    report = {
        "report_type": "calibration",
        "status": status,
        "created": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataset": benchmark.dataset,
        "dataset_version": benchmark.version,
        "dataset_sha256": benchmark.dataset_sha256,
        "skill": benchmark.skill.name,
        "live": args.live,
        "max_cost_usd": args.max_cost,
        "provenance": provenance,
        "human_labels_sha256": text_sha256(args.labels),
        "labels_provenance": label_provenance,
        "agreement_label": agreement_label(label_provenance["kind"]),
        "judge_prompt_version": load_prompt("evaluation/judge").version,
        "judge_model": model_for("evaluation/judge"),
        "usage": {
            "calls": usage.calls,
            "errors": usage.errors,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cost_usd": round(usage.cost_usd, 4),
        },
        "spend": ledger.spend(),
        "models_answered": ledger.models_answered(),
        "result": result_data,
    }
    with (out / "calibration.json").open("x", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    with (out / "calibration.md").open("x", encoding="utf-8", newline="\n") as file:
        file.write(render_calibration_md(CalibrationReport(**report)))
    with (out / "comparisons.jsonl").open("x", encoding="utf-8", newline="\n") as file:
        for row in rows:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
    kappa = "n/a" if result.cohen_kappa is None else f"{result.cohen_kappa:.3f}"
    print(
        f"{report['agreement_label']}: "
        f"{'n/a' if result.agreement is None else f'{result.agreement:.1%}'} "
        f"({result.matches}/{result.n}); "
        f"Cohen's kappa: {kappa} (informational); "
        f"{'PASSED' if result.passed else 'NOT PASSED'}"
    )
    print(f"spend cap: {spend_cap_text(report['spend'])}")
    print(f"calibration results written to {out}")
    return 0 if result.passed else 1


def _read_results(path: Path | None) -> tuple[dict[str, Any] | None, dict[str, str] | None]:
    """Per-prompt rubric results from a predictions file, and its name and sha256."""
    if path is None:
        return None, None
    try:
        data = path.read_bytes()
        results = load_prompt_results(data.decode("utf-8").splitlines())
    except (OSError, UnicodeDecodeError) as exc:
        raise ReportComparisonError(f"cannot read per-prompt results: {exc}") from exc
    return results, {"name": path.name, "sha256": hashlib.sha256(data).hexdigest()}


def _compare(args: argparse.Namespace) -> int:
    baseline_results, baseline_results_ref = _read_results(args.baseline_results)
    candidate_results, candidate_results_ref = _read_results(args.candidate_results)
    try:
        baseline_bytes = args.baseline.read_bytes()
        candidate_bytes = args.candidate.read_bytes()
        calibration_bytes = args.calibration.read_bytes() if args.calibration is not None else None
        baseline = json.loads(baseline_bytes)
        candidate = json.loads(candidate_bytes)
        calibration = json.loads(calibration_bytes) if calibration_bytes is not None else None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReportComparisonError(f"cannot read benchmark report: {exc}") from exc
    if not isinstance(baseline, dict) or not isinstance(candidate, dict):
        raise ReportComparisonError("benchmark reports must contain JSON objects")
    if calibration is not None and not isinstance(calibration, dict):
        raise ReportComparisonError("calibration report must contain a JSON object")
    result = compare_reports(
        baseline,
        candidate,
        calibration=calibration,
        baseline_results=baseline_results,
        candidate_results=candidate_results,
    )
    result["provenance"] = {
        "code": git_provenance(),
        "baseline_report": {
            "name": args.baseline.name,
            "sha256": hashlib.sha256(baseline_bytes).hexdigest(),
        },
        "candidate_report": {
            "name": args.candidate.name,
            "sha256": hashlib.sha256(candidate_bytes).hexdigest(),
        },
        "calibration_report": (
            {
                "name": args.calibration.name,
                "sha256": hashlib.sha256(calibration_bytes).hexdigest(),
            }
            if args.calibration is not None and calibration_bytes is not None
            else None
        ),
        "baseline_results": baseline_results_ref,
        "candidate_results": candidate_results_ref,
    }
    rendered = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.out is None:
        print(rendered, end="")
        return 0

    digest = hashlib.sha256(rendered.encode("utf-8")).hexdigest()
    checksum_path = args.out.with_name(args.out.name + ".sha256")
    if args.out.exists() or checksum_path.exists():
        raise FileExistsError(f"comparison output or checksum already exists: {args.out}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    output_created = False
    checksum_created = False
    try:
        with args.out.open("x", encoding="utf-8", newline="\n") as file:
            output_created = True
            file.write(rendered)
        with checksum_path.open("x", encoding="ascii", newline="\n") as file:
            checksum_created = True
            file.write(f"{digest}  {args.out.name}\n")
    except OSError:
        if checksum_created:
            checksum_path.unlink(missing_ok=True)
        if output_created:
            args.out.unlink(missing_ok=True)
        raise
    print(f"comparison written to {args.out}")
    print(f"SHA-256: {digest}")
    return 0


def _publish_gate(args: argparse.Namespace) -> int:
    results, results_ref = _read_results(args.results)
    try:
        report_bytes = args.report.read_bytes()
        report = json.loads(report_bytes)
        calibration_bytes = args.calibration.read_bytes() if args.calibration is not None else None
        calibration = json.loads(calibration_bytes) if calibration_bytes is not None else None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReportComparisonError(f"cannot read publish-gate input: {exc}") from exc
    if not isinstance(report, dict):
        raise ReportComparisonError("benchmark report must contain a JSON object")
    if calibration is not None and not isinstance(calibration, dict):
        raise ReportComparisonError("calibration report must contain a JSON object")

    result = publish_gate(report, calibration=calibration, results=results)
    result["provenance"] = {
        "code": git_provenance(),
        "report": {"name": args.report.name, "sha256": hashlib.sha256(report_bytes).hexdigest()},
        "calibration_report": (
            {
                "name": args.calibration.name,
                "sha256": hashlib.sha256(calibration_bytes).hexdigest(),
            }
            if args.calibration is not None and calibration_bytes is not None
            else None
        ),
        "results": results_ref,
    }
    rendered = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.out is None:
        print(rendered, end="")
        return 0

    digest = hashlib.sha256(rendered.encode("utf-8")).hexdigest()
    checksum_path = args.out.with_name(args.out.name + ".sha256")
    if args.out.exists() or checksum_path.exists():
        raise FileExistsError(f"publish-gate output or checksum already exists: {args.out}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    output_created = False
    checksum_created = False
    try:
        with args.out.open("x", encoding="utf-8", newline="\n") as file:
            output_created = True
            file.write(rendered)
        with checksum_path.open("x", encoding="ascii", newline="\n") as file:
            checksum_created = True
            file.write(f"{digest}  {args.out.name}\n")
    except OSError:
        if checksum_created:
            checksum_path.unlink(missing_ok=True)
        if output_created:
            args.out.unlink(missing_ok=True)
        raise
    print(f"publish-gate result written to {args.out}")
    print(f"SHA-256: {digest}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evaluation.harness")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser(
        "run", help="run every test prompt with and without skill instructions"
    )
    run.add_argument(
        "--release", type=Path, required=True, help="verified immutable benchmark release"
    )
    run.add_argument("--skill", required=True)
    run.add_argument(
        "--instructions", type=Path, required=True, help="compiled Claude or Codex instruction file"
    )
    run.add_argument(
        "--limit", type=int, default=0, help="run only the first N prompts (smoke test)"
    )
    run.add_argument("--concurrency", type=int, default=2)
    run.add_argument("--live", action="store_true", help="make real model calls (costs money)")
    run.add_argument("--max-cost", type=float, help=MAX_COST_HELP)
    run.add_argument("--out", type=Path)

    calibration = commands.add_parser("calibrate", help="measure judge agreement with human labels")
    calibration.add_argument("--release", type=Path, required=True)
    calibration.add_argument("--skill", required=True)
    calibration.add_argument(
        "--labels", type=Path, required=True, help="reviewed human-label JSONL"
    )
    calibration.add_argument("--concurrency", type=int, default=2)
    calibration.add_argument(
        "--live", action="store_true", help="make real judge calls (costs money)"
    )
    calibration.add_argument("--max-cost", type=float, help=MAX_COST_HELP)
    calibration.add_argument("--out", type=Path)

    compare = commands.add_parser(
        "compare", help="compare two completed reports from the same benchmark run conditions"
    )
    compare.add_argument("--baseline", type=Path, required=True)
    compare.add_argument("--candidate", type=Path, required=True)
    compare.add_argument("--calibration", type=Path, help="passed AI-16 calibration report")
    compare.add_argument("--out", type=Path, help="write comparison JSON and a .sha256 sidecar")
    for arm in ("baseline", "candidate"):
        compare.add_argument(
            f"--{arm}-results",
            type=Path,
            help=f"the {arm} run's predictions.jsonl (or tracked copy), for a report without "
            "metrics.rubric_items_by_prompt",
        )

    publish = commands.add_parser(
        "publish-gate", help="check a single benchmark report for first publication"
    )
    publish.add_argument("--report", type=Path, required=True)
    publish.add_argument("--calibration", type=Path, help="passed AI-16 calibration report")
    publish.add_argument("--out", type=Path, help="write gate JSON and a .sha256 sidecar")
    publish.add_argument(
        "--results",
        type=Path,
        help="the run's predictions.jsonl (or tracked copy), for a report without "
        "metrics.rubric_items_by_prompt",
    )

    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return _run(args)
        if args.command == "calibrate":
            return _calibrate(args)
        if args.command == "compare":
            return _compare(args)
        return _publish_gate(args)
    except (OSError, ValueError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
