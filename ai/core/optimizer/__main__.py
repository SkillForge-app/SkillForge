"""Preview the AI-23 work selected from an AI-24 priorities file.

Run from ai/:
    python -m core.optimizer plan --priorities examples/optimizer-priorities/priorities.json \
        --skill ai-engineer --version 1.0
"""

import argparse
import json
import sys
from pathlib import Path

from core.optimizer.priorities import OptimizerInputError, load_priorities, plan_optimization


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m core.optimizer")
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="preview eligible priority rows for one skill version")
    plan.add_argument("--priorities", required=True, type=Path)
    plan.add_argument("--skill", required=True)
    plan.add_argument("--version", required=True)
    args = parser.parse_args(argv)

    try:
        priorities = load_priorities(args.priorities)
        result = plan_optimization(priorities, skill=args.skill, version=args.version)
    except OptimizerInputError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    output = {
        "skill": result.skill,
        "version": result.version,
        "format_version": result.format_version,
        "as_of": result.as_of,
        "settings_version": result.settings_version,
        "inputs": {
            "ratings_sha256": result.ratings_sha256,
            "requests_sha256": result.requests_sha256,
        },
        "work_items": [
            {
                **item.priority.model_dump(mode="json"),
                "needs_benchmark_analysis": item.needs_benchmark_analysis,
            }
            for item in result.work_items
        ],
    }
    print(json.dumps(output, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
