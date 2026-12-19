"""Optimizer priorities (AI-24, contract A5) command line. Offline: reads files, no model calls.

python -m core.feedback priorities --ratings F --requests F --as-of 2026-11-30T00:00:00Z
python -m core.feedback priorities ... --out priorities.json   # write it, print the ranking
python -m core.feedback priorities ... --out priorities.json --check   # exit 1 if out of date
python -m core.feedback export-schema           # rewrite priorities.schema.json
python -m core.feedback export-schema --check   # exit 1 if it is out of date
"""

import argparse
import sys
from datetime import datetime
from pathlib import Path

from core.feedback.priorities import (
    compute_priorities,
    load_events,
    load_requests,
    render_priorities,
)
from core.feedback.types import SCHEMA_PATH, FeedbackInputError, PrioritiesFile, render_schema


def _as_of(text: str) -> datetime:
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        raise argparse.ArgumentTypeError("--as-of needs a time zone, e.g. 2026-11-30T00:00:00Z")
    return value


def export_schema(check: bool) -> int:
    expected = render_schema()
    current = SCHEMA_PATH.read_text(encoding="utf-8") if SCHEMA_PATH.exists() else ""
    if check:
        if current != expected:
            print(f"{SCHEMA_PATH} is out of date: run `python -m core.feedback export-schema`")
            return 1
        print("priorities.schema.json is current")
        return 0
    SCHEMA_PATH.write_text(expected, encoding="utf-8")
    print(f"wrote {SCHEMA_PATH}")
    return 0


def print_ranking(result: PrioritiesFile) -> None:
    print(f"{'rank':>4}  {'score':>8}  {'skill@version':<28} {'area':<19} fields")
    for p in result.priorities:
        flag = "  (insufficient evidence)" if p.insufficient_evidence else ""
        name = f"{p.skill}@{p.version}"
        fields = ", ".join(p.fields) or "-"
        print(f"{p.rank:>4}  {p.score:>8.6f}  {name:<28} {p.area:<19} {fields}{flag}")


def priorities(args: argparse.Namespace) -> int:
    try:
        events = load_events(args.ratings)
        links = load_requests(args.requests)
    except (OSError, FeedbackInputError) as exc:
        print(f"FAIL  {exc}", file=sys.stderr)
        return 2
    try:
        result = compute_priorities(events, links, as_of=args.as_of)
    except FeedbackInputError as exc:
        print(f"FAIL  {exc}", file=sys.stderr)
        return 2
    text = render_priorities(result)
    if args.out is None:
        if args.check:
            print("--check needs --out", file=sys.stderr)
            return 2
        sys.stdout.write(text)
        return 0
    if args.check:
        current = args.out.read_text(encoding="utf-8") if args.out.exists() else ""
        if current != text:
            print(f"{args.out} is out of date: rerun without --check")
            return 1
        print(f"{args.out} is current")
        return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"wrote {args.out}")
    print_ranking(result)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m core.feedback")
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export-schema", help="write or check the A5 JSON Schema")
    export.add_argument("--check", action="store_true")
    run = commands.add_parser("priorities", help="ratings in, optimizer priorities out")
    run.add_argument("--ratings", type=Path, required=True, help="DE-12 skill_rated JSONL")
    run.add_argument("--requests", type=Path, required=True, help="request links JSONL")
    run.add_argument("--as-of", type=_as_of, required=True, help="ISO time with a zone")
    run.add_argument("--out", type=Path, help="write the file here (default: print it)")
    run.add_argument("--check", action="store_true", help="compare with --out, write nothing")
    args = parser.parse_args(argv)
    if args.command == "export-schema":
        return export_schema(args.check)
    return priorities(args)


if __name__ == "__main__":
    sys.exit(main())
