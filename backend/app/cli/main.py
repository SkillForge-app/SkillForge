"""BE-15: SkillForge command-line entry point."""

import argparse
from zipfile import BadZipFile
import sys
from pathlib import Path

from fastapi import HTTPException

from backend.app.cli.compile import compile_skill
from backend.app.cli.create import create_skill
from backend.app.pipeline.core_adapter import PipelineUnavailable
from backend.app.cli.install import install_skill
from collections.abc import Sequence


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="skillforge",
        description="Create, compile and install agent skills.",
    )

    parser.add_argument(
        "--version",
        action="version",
        version="SkillForge 0.1.0",
    )

    commands = parser.add_subparsers(dest="command")

    compile_parser = commands.add_parser(
        "compile",
        help="Compile a local SkillSpec into a ZIP package.",
    )

    compile_parser.add_argument(
        "source",
        type=Path,
    )

    compile_parser.add_argument(
        "--platform",
        required=True,
        choices=["claude", "codex", "chatgpt", "generic"],
    )

    compile_parser.add_argument(
        "--output", "-o",
        required=True,
        type=Path,
    )

    install_parser = commands.add_parser(
        "install",
        help="Install a compiled skill into a local project.",
    )

    install_parser.add_argument(
        "package",
        type=Path,
    )

    install_parser.add_argument(
        "--destination", "-d",
        required=True,
        type=Path,
    )

    create_parser = commands.add_parser(
        "create",
        help="Create a SkillSpec using the AI pipeline.",
    )

    create_parser.add_argument("request")

    create_parser.add_argument(
        "--platform",
        required=True,
        choices=["claude", "codex"],
    )

    create_parser.add_argument(
        "--output", "-o",
        required=True,
        type=Path,
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "compile":
        try:
            compile_skill(
                args.source,
                args.platform,
                args.output,
            )
            return 0
        except HTTPException as exc:
            detail = exc.detail
            if isinstance(detail, dict):
                message = detail.get("message", "Safety screening failed.")
            else:
                message = "Safety screening failed."

            print(f"Error: {message}", file=sys.stderr)
            return 1
        except (ValueError, OSError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "install":
        try:
            install_skill(
                args.package,
                args.destination,
            )
            return 0
        except (ValueError, OSError, BadZipFile) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "create":
        try:
            create_skill(
                args.request,
                args.platform,
                args.output,
            )
            return 0
        except (ValueError, OSError, PipelineUnavailable, EOFError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            print("Creation cancelled.", file=sys.stderr)
            return 130

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
