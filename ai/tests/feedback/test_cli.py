"""`python -m core.feedback` (AI-24, contract A5). Offline; fake data only."""

from pathlib import Path

import pytest

from core.feedback import compute_priorities, render_priorities
from core.feedback.__main__ import main
from tests.feedback.helpers import AS_OF, AS_OF_TEXT, EXAMPLE, RATINGS, REQUESTS, fixture

ARGS = [
    "priorities",
    "--ratings",
    str(RATINGS),
    "--requests",
    str(REQUESTS),
    "--as-of",
    AS_OF_TEXT,
]


def test_priorities_print_the_file(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(ARGS) == 0
    expected = render_priorities(compute_priorities(*fixture(), as_of=AS_OF))
    assert capsys.readouterr().out == expected


def test_out_writes_the_file_and_prints_the_ranking(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "sub" / "priorities.json"
    assert main([*ARGS, "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == EXAMPLE.read_text(encoding="utf-8")
    printed = capsys.readouterr().out
    assert "1  0.237147  ai-engineer@1.0" in printed
    assert "(insufficient evidence)" in printed


def test_check_passes_on_the_checked_in_fake() -> None:
    assert main([*ARGS, "--out", str(EXAMPLE), "--check"]) == 0


def test_check_fails_when_the_file_is_out_of_date(tmp_path: Path) -> None:
    out = tmp_path / "priorities.json"
    out.write_text("{}\n", encoding="utf-8")
    assert main([*ARGS, "--out", str(out), "--check"]) == 1
    assert out.read_text(encoding="utf-8") == "{}\n"


def test_bad_input_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "ratings.jsonl"
    bad.write_text('{"event_id": "not-a-uuid"}\n', encoding="utf-8")
    argv = [*ARGS]
    argv[2] = str(bad)
    assert main(argv) == 2
    assert "ratings.jsonl:1" in capsys.readouterr().err


def test_as_of_without_a_time_zone_is_refused() -> None:
    with pytest.raises(SystemExit):
        main([*ARGS[:-1], "2026-11-30T00:00:00"])


def test_export_schema_check_passes() -> None:
    assert main(["export-schema", "--check"]) == 0
