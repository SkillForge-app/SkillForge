import argparse
import json
from pathlib import Path


MINIMUM_COVERAGE = 80.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    args = parser.parse_args()

    report = json.loads(
        args.report.read_text(encoding="utf-8")
    )

    failed = False

    for section in ("api", "compiler"):
        summaries = [
            data["summary"]
            for name, data in report["files"].items()
            if f"/backend/app/{section}/"
            in "/" + name.replace("\\", "/")
        ]

        total = sum(
            item["num_statements"]
            for item in summaries
        )

        covered = sum(
            item["covered_lines"]
            for item in summaries
        )

        if total == 0:
            print(f"{section}: FAIL - no coverage data")
            failed = True
            continue

        percent = covered / total * 100
        passed = percent >= MINIMUM_COVERAGE

        print(
            f"{section.upper()}: "
            f"{percent:.2f}% ({covered}/{total}) "
            f"- {'PASS' if passed else 'FAIL'}"
        )

        if not passed:
            failed = True

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
