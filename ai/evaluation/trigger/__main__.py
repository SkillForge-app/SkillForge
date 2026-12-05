"""AI-17 trigger accuracy evaluation.

python -m evaluation.trigger check-data --profiles <AI-14 profiles.json>
python -m evaluation.trigger run --profiles <AI-14 profiles.json> --live
"""

import argparse
import asyncio
import math
import sys
from datetime import UTC, datetime
from pathlib import Path

from core.llm import skill_run
from evaluation.common import AI_ROOT, live_guard, model_for
from evaluation.trigger.data import (
    TriggerProfile,
    TriggerRelease,
    load_profiles,
    load_release,
    profiles_sha256,
)
from evaluation.trigger.evaluate import (
    PROMPT_ID,
    build_cases,
    render_markdown,
    run_evaluation,
    write_report,
)

DEFAULT_RELEASE = AI_ROOT / "evaluation" / "benchmarks" / "seed" / "releases" / "1.0.0"
RUNS_DIR = AI_ROOT / "evaluation" / "trigger" / "runs"


def _data(args: argparse.Namespace) -> tuple[TriggerRelease, tuple[TriggerProfile, ...]]:
    release = load_release(args.release)
    profiles = load_profiles(args.profiles, release)
    return release, profiles


def check_data(args: argparse.Namespace) -> int:
    release, profiles = _data(args)
    profile_count = len(profiles)
    prompt_count = len(build_cases(release, profiles))
    print(
        f"{len(release.skills)} seed skills; {profile_count} skill/target descriptions; "
        f"{prompt_count} classifier calls"
    )
    print(f"dataset: {release.dataset} {release.version} ({release.dataset_sha256})")
    print("OK")
    return 0


def run_command(args: argparse.Namespace) -> int:
    if not math.isfinite(args.max_cost) or args.max_cost <= 0:
        raise ValueError("--max-cost must be a finite number greater than zero")
    if args.concurrency != 1:
        raise ValueError(
            "--max-cost requires --concurrency 1 so only one call can finish past the cap"
        )
    refused = live_guard(args.live, PROMPT_ID)
    if refused is not None:
        return refused
    release, profiles = _data(args)
    prompt_count = len(build_cases(release, profiles))
    print(
        f"about to classify {prompt_count} prompts with {model_for(PROMPT_ID)}; "
        f"spend limit ${args.max_cost:.2f}"
    )
    if args.live:
        print("Live calls may incur provider cost.")
    with skill_run("ai-17-trigger-evaluation", budget_usd=args.max_cost):
        report, outcomes = asyncio.run(
            run_evaluation(
                release,
                profiles,
                profiles_sha256(args.profiles),
                live=args.live,
                concurrency=args.concurrency,
            )
        )
    out = args.out or RUNS_DIR / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    write_report(report, outcomes, out)
    print(render_markdown(report), end="")
    print(f"report written to {out}")
    return 0 if report.status == "completed" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evaluation.trigger")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check-data", help="verify the release and trigger descriptions")
    check.add_argument("--release", type=Path, default=DEFAULT_RELEASE)
    check.add_argument("--profiles", type=Path, required=True)
    run = commands.add_parser("run", help="measure trigger precision and recall")
    run.add_argument("--release", type=Path, default=DEFAULT_RELEASE)
    run.add_argument("--profiles", type=Path, required=True)
    run.add_argument("--out", type=Path)
    run.add_argument("--concurrency", type=int, default=1)
    run.add_argument(
        "--max-cost",
        type=float,
        default=1.0,
        help="USD spend limit (default: 1.00); one in-flight call may finish past it",
    )
    run.add_argument("--live", action="store_true", help="call the real classifier model")
    args = parser.parse_args(argv)
    try:
        if args.command == "check-data":
            return check_data(args)
        return run_command(args)
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
