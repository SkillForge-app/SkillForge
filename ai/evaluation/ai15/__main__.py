"""python -m evaluation.ai15 run --source-run <E15 run folder> --backend-ref <commit> [--live]

Exit code of a --live run: 0 PASSED, 1 FAILED, 2 NOT DECIDED. Otherwise: 0 after a plan-only
run, 1 when a compiled package fails Backend's validator before refinement, 2 on an error.
"""

import argparse
import sys
from pathlib import Path

from evaluation.ai15.backend import BackendError
from evaluation.ai15.evaluate import run
from evaluation.reproduce.check import repo_root


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evaluation.ai15", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    go = commands.add_parser("run", help="compile, refine (--live), validate, report")
    go.add_argument("--source-run", type=Path, required=True, help="E15's seed run folder")
    go.add_argument("--backend-ref", required=True, help="the Backend commit (BE-09)")
    go.add_argument("--live", action="store_true", help="run the refiner: real, paid calls")
    go.add_argument("--budget-usd", type=float, default=None, help="stop the calls at this spend")
    args = parser.parse_args(argv)
    if args.budget_usd is not None and args.budget_usd <= 0:
        parser.error("--budget-usd must be > 0")
    if not (args.source_run / "predictions.jsonl").is_file():
        parser.error(f"not a run folder: {args.source_run}")
    try:
        return run(
            repo=repo_root(Path.cwd()),
            source_run=args.source_run.resolve(),
            backend_ref=args.backend_ref,
            live=args.live,
            budget_usd=args.budget_usd,
        )
    except (BackendError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
