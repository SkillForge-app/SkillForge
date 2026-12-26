"""AI-23 (E22) candidate script: offline parts only (no model call, no Backend tree)."""

import json
from pathlib import Path

import pytest

from evaluation.ai23.candidate import DEFAULT_PRIORITIES, load_source_spec, main, map_skill


def test_map_skill_renames_summaries_and_rows_without_touching_the_input() -> None:
    raw = json.loads(DEFAULT_PRIORITIES.read_text(encoding="utf-8"))
    before = json.dumps(raw, sort_keys=True)
    mapped = map_skill(raw, "nda-review")
    assert json.dumps(raw, sort_keys=True) == before
    names = [r["skill"] for r in [*mapped["skills"], *mapped["priorities"]]]
    assert "review-nda" not in names
    assert "nda-review" in names
    others = [r for r in raw["priorities"] if r["skill"] != "review-nda"]
    assert others == [r for r in mapped["priorities"] if r["skill"] not in {"nda-review"}]


def test_source_spec_other_than_e15_is_refused(tmp_path: Path) -> None:
    spec = tmp_path / "spec.json"
    spec.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="not E15's review-nda spec"):
        load_source_spec(spec)


def test_cli_refuses_wrong_spec_before_any_backend_or_model_step(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    spec = tmp_path / "spec.json"
    spec.write_text("{}", encoding="utf-8")
    code = main(["--source-spec", str(spec), "--rank", "4", "--out", str(tmp_path / "out")])
    assert code == 2
    assert "not E15's review-nda spec" in capsys.readouterr().err
    assert not (tmp_path / "out" / "baseline").exists()
