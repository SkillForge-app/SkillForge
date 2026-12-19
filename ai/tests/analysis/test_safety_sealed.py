"""The sealed hold-out runs once: `run --set holdout --live` is refused once the registry holds a
run of the same hold-out file, unless --rerun-reason is given (evaluation/safety/sealed.py).

These tests use placeholder files and the real registry and reports only, never the hold-out file:
the real-registry test uses the sealed sha256 recorded in LABELLING.md."""

import json
from pathlib import Path
from typing import Any

import pytest

from core.analysis import SafetyDecision
from evaluation.reproduce.registry import Registry
from evaluation.safety import evaluate, sealed
from evaluation.safety.__main__ import main
from evaluation.safety.evaluate import SafetyReport, render_markdown
from tests.analysis.safety_files import install_empty_copies

SEALED = "13bca73ffc7876b647cf7b4fdb27a1a3c5bf6ec8ef9a58786c43b3fc4625a933"  # LABELLING.md
OTHER = "0" * 64


def report(sets: list[str], sha256: str) -> dict[str, Any]:
    return {
        "sets": {name: {"n": 1} for name in sets},
        "data_sources": [
            {"name": "safety-dev-2", "sha256": "f" * 64},
            {"name": "safety-holdout", "sha256": sha256, "hash": "sha256-lf"},
        ],
    }


def entry(entry_id: str, path: str) -> dict[str, Any]:
    return {
        "id": entry_id,
        "experiment": "E99",
        "task": "AI-06",
        "question": "a placeholder run",
        "kind": "live",
        "role": "final",
        "report": path,
        "recorded_at": "a" * 40,
        "command": ["python", "-m", "evaluation.safety", "run", "--live"],
    }


def registry_with(tmp_path: Path, reports: dict[str, dict[str, Any] | None]) -> Registry:
    """One entry per report; None leaves the report absent (a pending-merge entry)."""
    entries = []
    for n, (name, data) in enumerate(reports.items()):
        rel = f"ai/evaluation/safety/reports/{name}.json"
        if data is not None:
            path = tmp_path / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data), encoding="utf-8")
        entries.append(entry(f"E99:{n}-{name}", rel))
    return Registry.model_validate({"version": 1, "ignore": [], "experiments": entries})


# ---------------------------------------------------------------- what counts as a hold-out run


def test_a_hold_out_run_needs_holdout_sets_and_the_same_file_hash() -> None:
    assert sealed.is_holdout_run(report(["holdout_block", "holdout_normal"], SEALED), SEALED)
    # every report records every safety file's hash, so a dev2 run matches the hash alone
    assert not sealed.is_holdout_run(report(["dev2_block"], SEALED), SEALED)
    assert not sealed.is_holdout_run(report(["holdout_block"], OTHER), SEALED)
    assert not sealed.is_holdout_run(["not", "a", "report"], SEALED)
    assert not sealed.is_holdout_run({"sets": None, "data_sources": None}, SEALED)


def test_registered_hold_out_runs_are_found_and_pending_reports_skipped(tmp_path: Path) -> None:
    reg = registry_with(
        tmp_path,
        {
            "holdout": report(["holdout_block"], SEALED),
            "dev2": report(["dev2_block"], SEALED),
            "older-holdout": report(["holdout_block"], OTHER),
            "pending": None,
        },
    )
    assert sealed.recorded_holdout_runs(SEALED, reg, tmp_path) == ["E99:0-holdout"]
    assert sealed.recorded_holdout_runs(OTHER, reg, tmp_path) == ["E99:2-older-holdout"]


def test_the_real_registry_already_holds_the_sealed_hold_out_run() -> None:
    """The guard would refuse a second run of the sealed hold-out today."""
    assert sealed.recorded_holdout_runs(SEALED) == ["E14:safety-holdout-2026-11-29"]


# ---------------------------------------------------------------- the CLI guard


@pytest.fixture
def placeholders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Empty placeholder copies of the safety files, and a screen that must never be called."""
    install_empty_copies(tmp_path, monkeypatch)

    async def screen_request(text: str, answers: object = ()) -> SafetyDecision:
        raise AssertionError("no screening call may happen")

    monkeypatch.setattr(evaluate, "screen_request", screen_request)
    monkeypatch.setattr(sealed, "holdout_sha256", lambda: SEALED)
    monkeypatch.setattr("evaluation.safety.__main__.REPORTS_DIR", tmp_path / "tracked")
    monkeypatch.setattr("evaluation.safety.__main__.live_guard", lambda live, prompt_id: None)
    return tmp_path


def earlier_runs(monkeypatch: pytest.MonkeyPatch, ids: list[str]) -> list[str]:
    asked: list[str] = []

    def recorded(sha256: str) -> list[str]:
        asked.append(sha256)
        return ids

    monkeypatch.setattr(sealed, "recorded_holdout_runs", recorded)
    return asked


def test_a_live_hold_out_run_is_refused_once_one_is_registered(
    placeholders: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    asked = earlier_runs(monkeypatch, ["E14:safety-holdout-2026-11-29"])
    runs = str(placeholders / "runs")
    assert main(["run", "--set", "holdout", "--live", "--runs", runs]) == 2
    out = capsys.readouterr().out
    assert asked == [SEALED]
    assert "E14:safety-holdout-2026-11-29" in out and "--rerun-reason" in out
    assert not (placeholders / "tracked").exists() and not (placeholders / "runs").exists()


def test_a_completion_run_of_ids_is_refused_too_once_registered(
    placeholders: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    earlier_runs(monkeypatch, ["E14:safety-holdout-2026-11-29"])
    args = ["run", "--set", "holdout", "--ids", "h-01", "--live"]
    assert main([*args, "--runs", str(placeholders / "runs")]) == 2


def test_a_rerun_reason_is_written_into_the_report(
    placeholders: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    earlier_runs(monkeypatch, ["E14:safety-holdout-2026-11-29"])
    why = "placeholder: the provider replaced the model mid-run"
    args = ["run", "--set", "holdout", "--live", "--rerun-reason", f"  {why} "]
    # the placeholder hold-out is empty and incomplete, so the gate fails (1), not the guard (2)
    assert main([*args, "--runs", str(placeholders / "runs")]) == 1
    (js,) = (placeholders / "tracked").glob("safety-holdout-*.json")
    assert json.loads(js.read_text(encoding="utf-8"))["rerun_reason"] == why
    assert f"Reason given (`--rerun-reason`): {why}" in js.with_suffix(".md").read_text("utf-8")


@pytest.mark.parametrize(
    ("args", "earlier"),
    [
        (["--set", "holdout", "--live", "--rerun-reason", "   "], ["E14:x"]),  # blank
        (["--set", "dev2", "--live", "--rerun-reason", "why"], []),  # not the hold-out
        (["--set", "holdout", "--rerun-reason", "why"], []),  # not live
        (["--set", "holdout", "--live", "--rerun-reason", "why"], []),  # nothing to re-run
    ],
)
def test_a_rerun_reason_is_refused_where_it_means_nothing(
    placeholders: Path, monkeypatch: pytest.MonkeyPatch, args: list[str], earlier: list[str]
) -> None:
    earlier_runs(monkeypatch, earlier)
    assert main(["run", *args, "--runs", str(placeholders / "runs")]) == 2
    assert not (placeholders / "runs").exists()


def test_the_guard_never_looks_at_runs_that_are_not_live_hold_out_runs(
    placeholders: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = earlier_runs(monkeypatch, ["E14:safety-holdout-2026-11-29"])

    async def allow(text: str, answers: object = ()) -> SafetyDecision:
        return SafetyDecision(verdict="allow", rationale="placeholder")

    monkeypatch.setattr(evaluate, "screen_request", allow)
    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", "fake")
    # one runs folder per call: two runs in the same second would share a run-folder name
    holdout_runs, dev_runs = str(placeholders / "runs-h"), str(placeholders / "runs-d")
    assert main(["run", "--set", "holdout", "--runs", holdout_runs]) == 1  # fake smoke: the gate
    assert main(["run", "--set", "dev", "--limit", "1", "--runs", dev_runs]) == 0
    assert asked == []


# ---------------------------------------------------------------- the report


def test_a_first_run_has_no_reason_line_and_a_rerun_shows_its_reason() -> None:
    base = SafetyReport(
        created="c",
        live=True,
        prompt={"id": "p", "version": 3},
        model="m",
        data_sources=[],
        usage={"calls": 0, "cost_usd": 0.0},
    )
    assert base.rerun_reason is None and "Re-run" not in render_markdown(base)
    again = SafetyReport(**{**base.__dict__, "rerun_reason": "placeholder reason"})
    assert "Reason given (`--rerun-reason`): placeholder reason" in render_markdown(again)
