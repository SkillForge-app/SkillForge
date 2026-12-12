"""E19 (AI-15 verification): the skeleton check, the verdict, the tracked lines, and a whole run
with Backend and the model faked (CI has neither E15's run folder nor a Backend export)."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from evaluation import ai15_refiner
from evaluation.ai15 import SKILLS
from evaluation.ai15 import __main__ as cli
from evaluation.ai15 import evaluate as ev
from evaluation.ai15.structure import skeleton, skeleton_errors
from evaluation.reproduce.track import TrackError, bad_fields, canonical, convert_line
from evaluation.reproduce.twins import render_current

SKILL_MD = (
    '---\nname: demo\ndescription: "Reviews things. Use when: reviewing."\n---\n\n'
    "# Demo\n\n> Reviews things.\n\n**Name:** demo\n**Kind:** task\n\n"
    "## When to use\n- reviewing a thing\n- checking a thing\n\n"
    "## Steps\n1. Read the input\n2. Write the result\n\n"
    "Request: $ARGUMENTS\n\n## Sources\n- Page: https://example.org/a\n\n"
    "Template: `templates/out.md`\n"
)


def _package(root: Path, skill_md: str = SKILL_MD) -> Path:
    (root / ".claude/skills/demo").mkdir(parents=True)
    (root / ".claude/skills/demo/SKILL.md").write_text(skill_md, encoding="utf-8", newline="\n")
    (root / ".claude/settings.json").write_text('{"permissions": {}}\n', encoding="utf-8")
    return root


# ------------------------------------------------------------------ the skeleton check


def test_wording_only_changes_pass(tmp_path: Path) -> None:
    before = _package(tmp_path / "a")
    reworded = (
        SKILL_MD.replace("reviewing a thing", "reviewing one thing")
        .replace("Read the input", "Read the whole input")
        .replace("Reviews things. Use", "Reviews things carefully. Use")
    )
    assert skeleton_errors(before, _package(tmp_path / "b", reworded)) == []


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("## Steps", "## The steps", "block skeleton changed"),
        ("- checking a thing\n", "", "block skeleton changed"),
        ("2. Write", "- Write", "block skeleton changed"),
        ("**Kind:** task", "**Kind:** role", "block skeleton changed"),
        ("**Name:** demo", "**Title:** demo", "block skeleton changed"),
        ("$ARGUMENTS", "the request", "$PLACEHOLDER tokens changed"),
        ("https://example.org/a", "https://example.org/b", "bare URLs changed"),
        ("name: demo", "name: demo-2", "frontmatter value 'name' changed"),
        ("---\n\n# Demo", "extra: 1\n---\n\n# Demo", "frontmatter keys"),
    ],
)
def test_structure_changes_are_caught(tmp_path: Path, old: str, new: str, expected: str) -> None:
    assert SKILL_MD.count(old) == 1
    before = _package(tmp_path / "a")
    errors = skeleton_errors(before, _package(tmp_path / "b", SKILL_MD.replace(old, new)))
    assert any(expected in e for e in errors), errors


def test_file_list_and_other_files_are_compared(tmp_path: Path) -> None:
    before = _package(tmp_path / "a")
    after = _package(tmp_path / "b")
    (after / ".claude/settings.json").write_text('{"permissions": {"allow": []}}\n')
    (after / "extra.md").write_text("# Extra\n")
    errors = skeleton_errors(before, after)
    assert any("file list changed" in e for e in errors)
    assert any("non-Markdown file changed" in e for e in errors)


def test_paragraph_lines_merge_and_code_is_exact() -> None:
    assert skeleton("One line.\nTwo lines.\n") == skeleton("One longer line only.\n")
    assert skeleton("```\na\n```\n") != skeleton("```\nb\n```\n")


# ------------------------------------------------------------------ the verdict


def _line(skill: str, error: str | None = None, **predicted: Any) -> dict[str, Any]:
    base = {
        "md_files": 5,
        "refined": error is None,
        "refined_files": 5,
        "fallback_files": 0,
        "changed_files": 5,
        "baseline_valid": True,
        "package_valid": True,
        "structure_ok": True,
        "skeleton_ok": True,
    }
    return {
        "id": ev.tracked_id(skill),
        "expected": {},
        "predicted": {**base, **predicted},
        "error": error,
    }


def test_all_three_pass() -> None:
    result = ev.score([_line(s) for s in SKILLS])
    assert result["verdict"] == "PASSED"
    assert result["metrics"]["passed"] == 3
    assert result["metrics"]["changed_files"] == 15


@pytest.mark.parametrize("check", ["package_valid", "structure_ok", "skeleton_ok", "refined"])
def test_one_failed_check_fails_ai15(check: str) -> None:
    lines = [_line(s) for s in SKILLS]
    lines[1]["predicted"][check] = False
    result = ev.score(lines)
    assert result["verdict"] == "FAILED"
    assert result["packages"][SKILLS[1]]["result"] == "failed"


@pytest.mark.parametrize(
    ("error", "verdict"),
    [("provider_error", "NOT DECIDED"), ("budget", "NOT DECIDED"), ("parse_error", "FAILED")],
)
def test_errors(error: str, verdict: str) -> None:
    lines = [_line(s) for s in SKILLS[:2]]
    lines.append(_line(SKILLS[2], error, package_valid=None, structure_ok=None, skeleton_ok=None))
    assert ev.score(lines)["verdict"] == verdict


def test_a_missing_package_is_not_a_pass() -> None:
    assert ev.score([_line(s) for s in SKILLS[:2]])["verdict"] == "NOT DECIDED"


def test_a_package_with_no_changed_file_fails() -> None:
    """RULE (c), amended 2026-12-08: a package whose files all fell back (or came back
    identical) fails, even though it passes the validator and both structure checks."""
    lines = [_line(s) for s in SKILLS]
    lines[0]["predicted"].update(fallback_files=5, refined_files=0, changed_files=0)
    result = ev.score(lines)
    assert result["verdict"] == "FAILED"
    assert result["packages"][SKILLS[0]]["result"] == "failed"


def test_some_fallbacks_are_reported_not_gated() -> None:
    lines = [_line(s, fallback_files=4, refined_files=1, changed_files=1) for s in SKILLS]
    result = ev.score(lines)
    assert result["verdict"] == "PASSED"
    assert result["metrics"]["fallback_files"] == 12


# ------------------------------------------------------------------ tracked lines


def _raw(skill: str, **values: Any) -> dict[str, Any]:
    row = {
        "record_type": "ai15_package",
        "set": "seed",
        "id": f"seed:{skill}/req-1",
        "md_files": 5,
        "refined": True,
        "refined_files": 5,
        "fallback_files": 0,
        "changed_files": 4,
        "baseline_valid": True,
        "package_valid": True,
        "structure_ok": True,
        "skeleton_ok": True,
        "error": None,
    }
    return {**row, **values}


def test_tracked_line_keeps_counts_and_flags_only() -> None:
    known = {ev.tracked_id(s) for s in SKILLS}
    line = convert_line(_raw("review-nda", error="BudgetExceeded"), known)
    assert line["id"] == "seed:seed:review-nda/req-1"
    assert line["error"] == "budget"
    assert line["predicted"]["changed_files"] == 4
    assert bad_fields([line], known) == []


@pytest.mark.parametrize(
    "values",
    [{"changed_files": "four"}, {"package_valid": "yes"}, {"md_files": 1000}, {"refined": 1}],
)
def test_tracked_line_refuses_values_outside_the_vocabulary(values: dict[str, Any]) -> None:
    with pytest.raises(TrackError):
        convert_line(_raw("review-nda", **values), {ev.tracked_id(s) for s in SKILLS})


def test_tracked_line_refuses_an_unknown_id() -> None:
    with pytest.raises(TrackError):
        convert_line(_raw("not-a-seed-skill"), {ev.tracked_id(s) for s in SKILLS})


# ------------------------------------------------------------------ a whole run, faked


def _fake_backend(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, invalid: set[str]) -> None:
    @contextmanager
    def tree(repo: Path, ref: str) -> Iterator[tuple[Path, str]]:
        yield tmp_path, "b" * 40

    def compile_claude(tree: Path, spec: dict[str, Any]) -> dict[str, str]:
        return {
            ".claude/skills/demo/SKILL.md": SKILL_MD.replace("demo", spec["skill"]),
            ".claude/settings.json": '{"permissions": {}}\n',
        }

    def validate(tree: Path, files: dict[str, str], platform: str) -> str | None:
        skill_md = next(text for name, text in files.items() if name.endswith("SKILL.md"))
        return "Invalid skill description." if "CHANGED" in skill_md and invalid else None

    monkeypatch.setattr("evaluation.ai15.backend.backend_tree", tree)
    monkeypatch.setattr("evaluation.ai15.backend.compile_claude", compile_claude)
    monkeypatch.setattr("evaluation.ai15.backend.validate", validate)
    monkeypatch.setattr(
        ev,
        "_source",
        lambda run: {"entry": "E15", "run": run.name, "predictions_sha256": "0" * 64, "specs": {}},
    )
    monkeypatch.setattr(ev, "known_ids", lambda repo, commit: {ev.tracked_id(s) for s in SKILLS})
    monkeypatch.setattr(ev, "live_guard", lambda live, prompt_id: None)
    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", "fake")


def _source_run(tmp_path: Path) -> Path:
    run = tmp_path / "e15"
    (run / "specs").mkdir(parents=True)
    for skill in SKILLS:
        (run / "specs" / f"seed_{skill}_req-1.json").write_text(json.dumps({"skill": skill}))
    return run


def _run(tmp_path: Path, live: bool, timeout_for: str | None = None) -> tuple[int, list[str]]:
    printed: list[str] = []

    def refine(before: Path, after: Path, live: bool) -> int:
        if before.name == timeout_for:
            raise TimeoutError
        argv = ["--before", str(before), "--after", str(after), "--platform", "claude"]
        return ai15_refiner.main(argv)  # the fake backend: no --live

    code = ev.run(
        repo=tmp_path,
        source_run=_source_run(tmp_path),
        backend_ref="Backend",
        live=live,
        budget_usd=0.2,
        runs_dir=tmp_path / "runs",
        reports_dir=tmp_path / "reports",
        refine=refine,
        out=printed.append,
    )
    return code, printed


def _fake_model(monkeypatch: pytest.MonkeyPatch, change: str) -> None:
    async def fake_complete(
        prompt_id: str, inputs: dict[str, str], output_model: type[BaseModel]
    ) -> BaseModel:
        text = inputs["artifact_markdown"].replace("reviewing a thing", change)
        return output_model(content=text)

    monkeypatch.setattr("evaluation.ai15_refiner.complete", fake_complete)


def test_plan_only_makes_no_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_backend(monkeypatch, tmp_path, invalid=set())

    async def no_call(*args: Any) -> None:
        raise AssertionError("a model call in plan mode")

    monkeypatch.setattr("evaluation.ai15_refiner.complete", no_call)
    code, printed = _run(tmp_path, live=False)
    assert code == 0
    assert "Model calls: 3" in "\n".join(printed)
    assert not (tmp_path / "reports").exists()


def test_a_passing_run_reports_and_rescores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_backend(monkeypatch, tmp_path, invalid=set())
    _fake_model(monkeypatch, "reviewing one thing")
    code, printed = _run(tmp_path, live=True)
    assert code == 0, printed
    report_path = next((tmp_path / "reports").glob("ai15-verify-*.json"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["verdict"] == "PASSED"
    assert report["metrics"]["changed_files"] == 3
    # the .md is what the .json renders to (twins), and the tracked file re-scores to the report
    assert render_current("ai15", report) == report_path.with_suffix(".md").read_text("utf-8")
    run_dir = tmp_path / "runs" / report["run"]
    tracked = [json.loads(x) for x in (run_dir / "tracked.jsonl").read_text().splitlines()]
    assert canonical(tracked) == (run_dir / "tracked.jsonl").read_text()
    assert {k: report[k] for k in ("packages", "metrics", "verdict")} == ev.score(tracked)


def test_a_validator_failure_after_refinement_fails_ai15(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_backend(monkeypatch, tmp_path, invalid={"yes"})
    _fake_model(monkeypatch, "reviewing a CHANGED thing")
    code, _ = _run(tmp_path, live=True)
    assert code == 1
    report = json.loads(next((tmp_path / "reports").glob("ai15-verify-*.json")).read_text())
    assert report["verdict"] == "FAILED"
    assert report["details"]["review-nda"]["validator"] == "Invalid skill description."


def test_a_timeout_leaves_ai15_not_decided_and_exits_2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _fake_backend(monkeypatch, tmp_path, invalid=set())
    _fake_model(monkeypatch, "reviewing one thing")
    code, printed = _run(tmp_path, live=True, timeout_for=SKILLS[1])
    assert code == 2, printed
    report = json.loads(next((tmp_path / "reports").glob("ai15-verify-*.json")).read_text())
    assert report["verdict"] == "NOT DECIDED"
    assert report["packages"][SKILLS[1]]["error"] == "timeout"


@pytest.mark.parametrize(("verdict", "code"), [("PASSED", 0), ("FAILED", 1), ("NOT DECIDED", 2)])
def test_the_command_exits_with_the_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verdict: str, code: int
) -> None:
    """`python -m evaluation.ai15 run` hands run()'s code to the shell: a script can gate on it."""
    assert ev.EXIT_CODES[verdict] == code
    source = tmp_path / "e15"
    source.mkdir()
    (source / "predictions.jsonl").write_text("")
    monkeypatch.setattr(cli, "repo_root", lambda cwd: tmp_path)
    monkeypatch.setattr(cli, "run", lambda **kwargs: ev.EXIT_CODES[verdict])
    argv = ["run", "--source-run", str(source), "--backend-ref", "Backend", "--live"]
    assert cli.main(argv) == code
