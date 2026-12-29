"""E19 (AI-15): compile, refine, validate; the cost estimate; the report and its scoring.

`score()` is the one place the verdict is computed: the live run scores the id-only lines it is
about to track, and `reproduce check` re-scores the tracked file with the same function.
"""

import hashlib
import json
import logging
import sys
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

from core.llm import load_config, load_prompt
from core.llm.usage import UsageTotals, skill_run
from evaluation import ai15_refiner
from evaluation.ai15 import BACKEND_PLATFORM, PLATFORM, RULE, SKILLS, SOURCE_ENTRY
from evaluation.ai15 import backend as be
from evaluation.ai15.structure import skeleton_errors
from evaluation.ai15_package_check import compare_packages
from evaluation.architect.estimate import CALIBRATION_SOURCE, CHARS_PER_TOKEN
from evaluation.common import AI_ROOT, live_guard, write_eval_report
from evaluation.reproduce.registry import load_registry
from evaluation.reproduce.rescore import known_ids
from evaluation.reproduce.track import canonical, convert_line, error_class

REPORTS_DIR = AI_ROOT / "evaluation" / "ai15" / "reports"
RUNS_DIR = AI_ROOT / "evaluation" / "ai15" / "runs"
PROMPT_ID = ai15_refiner.PROMPT_ID
LLM_LOGGER = "skillforge.llm"

# Output tokens per character written, measured on the closest live analogue: E15's
# writers/references calls (Sonnet 5.5, Markdown-bound text in a JSON reply). Its call log
# (runs/20261129T230704Z/calls.jsonl, untracked) has 35 calls with 20,115 output tokens, and
# the 22 reference files they produced hold 28,880 characters: 1.44 characters per output
# token, thinking and repairs included. The refiner re-emits each file whole.
OUTPUT_CALIBRATION: dict[str, Any] = {
    "source": "E15:architect-seed-2026-11-29, writers/references calls (Sonnet 5.5)",
    "output_tokens": 20_115,
    "calls": 35,
    "written_chars": 28_880,
}
OUTPUT_CHARS_PER_TOKEN = OUTPUT_CALIBRATION["written_chars"] / OUTPUT_CALIBRATION["output_tokens"]
# Errors that say nothing about the refiner: the run must be repeated (RULE).
NOT_DECIDING = ("provider_error", "timeout", "budget")
# The live run's exit code is its verdict, so a script or CI step can gate on it. The other
# exits: 0 for plan only, 1 when the baseline fails before any call, 2 for a usage error.
EXIT_CODES = {"PASSED": 0, "FAILED": 1, "NOT DECIDED": 2}
TRACKED = (
    "md_files",
    "refined",
    "refined_files",
    "fallback_files",
    "changed_files",
    "baseline_valid",
    "package_valid",
    "structure_ok",
    "skeleton_ok",
)


def tracked_id(skill: str) -> str:
    return f"seed:seed:{skill}/req-1"


# ------------------------------------------------------------------ scoring (shared with rescore)


def score(lines: list[dict[str, Any]]) -> dict[str, Any]:
    """{packages, metrics, verdict} from id-only lines (track.convert_line's form)."""
    packages: dict[str, dict[str, Any]] = {}
    errors: Counter[str] = Counter()
    failed = passed = 0
    for line in lines:
        p, error = line["predicted"], line["error"]
        skill = str(line["id"]).rsplit(":", 1)[-1].split("/", 1)[0]
        checks = [p.get(k) for k in ("package_valid", "structure_ok", "skeleton_ok")]
        # RULE (c), amended 2026-12-08: at least one file changed (a fallback never changes one)
        changed = int(p.get("changed_files") or 0) >= 1
        ok = (
            error is None
            and p.get("refined") is True
            and all(c is True for c in checks)
            and changed
        )
        bad = (error is not None and error not in NOT_DECIDING) or (
            error is None
            and (
                p.get("refined") is False
                or any(c is False for c in checks)
                or (p.get("refined") is True and not changed)
            )
        )
        passed += ok
        failed += bad
        if error is not None:
            errors[error] += 1
        packages[skill] = {
            "id": line["id"],
            **{k: p.get(k) for k in TRACKED},
            "error": error,
            "result": "passed" if ok else "failed" if bad else "not decided",
        }
    complete = {line["id"] for line in lines} == {tracked_id(s) for s in SKILLS}
    verdict = (
        "FAILED"
        if failed
        else "PASSED"
        if complete and passed == len(SKILLS) == len(lines)
        else "NOT DECIDED"
    )
    metrics = {
        "packages": len(lines),
        "passed": passed,
        "failed": failed,
        "md_files": sum(int(p["md_files"] or 0) for p in packages.values()),
        "refined_files": sum(int(p["refined_files"] or 0) for p in packages.values()),
        "fallback_files": sum(int(p["fallback_files"] or 0) for p in packages.values()),
        "changed_files": sum(int(p["changed_files"] or 0) for p in packages.values()),
        "errors": dict(errors),
    }
    return {"packages": packages, "metrics": metrics, "verdict": verdict}


# ------------------------------------------------------------------ estimate (no model call)


def _prices() -> tuple[str, dict[str, Any], dict[str, Any]]:
    config = load_config()
    role = config.role(load_prompt(PROMPT_ID).meta.model_role)
    primary = config.info_for(role.model)
    infos = [i for i in (config.info_for(m) for m in (role.model, *role.fallbacks)) if i]
    if not primary or not infos:
        raise LookupError(f"no prices for {role.model}")
    return role.model, primary, max(infos, key=lambda i: float(i["output_cost_per_token"]))


def _cost(info: dict[str, Any], tokens_in: float, tokens_out: float) -> float:
    return tokens_in * float(info["input_cost_per_token"]) + tokens_out * float(
        info["output_cost_per_token"]
    )


def _markdown_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".md")


def estimate(packages: dict[str, Path]) -> dict[str, Any]:
    """Calls and cost before the run. Input: every first call rendered as it will be sent, plus
    the reply schema, at the architect estimate's measured input ratio. Output: each file's
    characters at OUTPUT_CHARS_PER_TOKEN. expected: one call per Markdown file. high: every file
    also needs its one repair call (input: the prompt again with the refined text and errors;
    output: the file again). worst: high, every call on the role's most expensive model."""
    prompt = load_prompt(PROMPT_ID)
    schema = len(json.dumps(ai15_refiner.RefinedMarkdown.model_json_schema()))
    model, primary, worst_info = _prices()
    per: dict[str, Any] = {}
    calls = in_chars = out_chars = 0
    for skill, root in packages.items():
        files = _markdown_files(root)
        rendered = 0
        written = 0
        for path in files:
            text = path.read_text(encoding="utf-8")
            messages = prompt.render(
                {
                    "artifact_path": path.relative_to(root).as_posix(),
                    "platform": PLATFORM,
                    "artifact_markdown": text,
                    "check_errors": "None",
                }
            )
            rendered += sum(len(m["content"]) for m in messages) + schema
            written += len(text)
        per[skill] = {"md_files": len(files), "prompt_chars": rendered, "file_chars": written}
        calls += len(files)
        in_chars += rendered
        out_chars += written
    tokens_in = in_chars / CHARS_PER_TOKEN
    tokens_out = out_chars / OUTPUT_CHARS_PER_TOKEN
    expected = _cost(primary, tokens_in, tokens_out)
    high = _cost(primary, 2 * tokens_in + tokens_out, 2 * tokens_out)
    worst = _cost(worst_info, 2 * tokens_in + tokens_out, 2 * tokens_out)
    return {
        "model": model,
        "calls": calls,
        "calls_high": 2 * calls,
        "prompt_chars": in_chars,
        "file_chars": out_chars,
        "input_tokens": round(tokens_in),
        "output_tokens": round(tokens_out),
        "expected_usd": round(expected, 4),
        "high_usd": round(high, 4),
        "worst_usd": round(worst, 4),
        "input_chars_per_token": round(CHARS_PER_TOKEN, 3),
        "input_calibration": CALIBRATION_SOURCE,
        "output_chars_per_token": round(OUTPUT_CHARS_PER_TOKEN, 3),
        "output_calibration": OUTPUT_CALIBRATION["source"],
        "packages": per,
    }


# ------------------------------------------------------------------ the run


@dataclass
class AI15Report:
    created: str
    live: bool
    model: str
    prompt: str
    prompt_sha256: str
    backend_commit: str
    platform: str
    source: dict[str, Any]
    environment: dict[str, str]
    rule: str
    estimate: dict[str, Any]
    budget_usd: float | None
    packages: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    verdict: str = "NOT DECIDED"
    details: dict[str, Any] = field(default_factory=dict)  # the failure messages, per skill
    usage: dict[str, Any] = field(default_factory=dict)
    stopped: str | None = None


class _CallLog(logging.Handler):
    """Appends each CallRecord (metadata only, never content) to calls.jsonl."""

    def __init__(self, path: Path) -> None:
        super().__init__(level=logging.INFO)
        self.path = path

    def emit(self, record: logging.LogRecord) -> None:
        data = getattr(record, "llm_call", None)
        if isinstance(data, dict):
            with self.path.open("a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(data, default=str) + "\n")


@contextmanager
def _logging_calls(path: Path) -> Iterator[None]:
    logger = logging.getLogger(LLM_LOGGER)
    handler, level = _CallLog(path), logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        yield
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _source(source_run: Path) -> dict[str, Any]:
    """The E15 run folder, checked against E15's registry entry (its raw predictions' hash)."""
    entry = load_registry().entry(SOURCE_ENTRY)
    if entry.tracked_run is None:
        raise ValueError(f"{SOURCE_ENTRY} has no tracked run")
    found = _sha256(source_run / "predictions.jsonl")
    if found != entry.tracked_run.source_sha256:
        raise ValueError(f"{source_run} is not {SOURCE_ENTRY}'s run (predictions.jsonl hash)")
    specs = {s: source_run / "specs" / f"seed_{s}_req-1.json" for s in SKILLS}
    return {
        "entry": SOURCE_ENTRY,
        "run": source_run.name,
        "predictions_sha256": found,
        "specs": {s: _sha256(p) for s, p in specs.items()},
    }


def _changed(before: Path, after: Path) -> int:
    return sum(
        (after / p.relative_to(before)).read_bytes() != p.read_bytes()
        for p in _markdown_files(before)
    )


Refine = Callable[[Path, Path, bool], int]


def _refine(before: Path, after: Path, live: bool) -> int:
    argv = ["--before", str(before), "--after", str(after), "--platform", PLATFORM]
    return ai15_refiner.main([*argv, "--live"] if live else argv)


def run(
    *,
    repo: Path,
    source_run: Path,
    backend_ref: str,
    live: bool,
    budget_usd: float | None,
    runs_dir: Path = RUNS_DIR,
    reports_dir: Path = REPORTS_DIR,
    refine: Refine = _refine,
    out: Callable[[str], None] = print,
) -> int:
    source = _source(source_run)
    created = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    run_dir = runs_dir / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir.mkdir(parents=True)
    prompt = load_prompt(PROMPT_ID)
    with be.backend_tree(repo, backend_ref) as (tree, commit):
        befores: dict[str, Path] = {}
        baseline: dict[str, str | None] = {}
        for skill in SKILLS:
            spec_path = source_run / "specs" / f"seed_{skill}_req-1.json"
            files = be.compile_claude(tree, json.loads(spec_path.read_text(encoding="utf-8")))
            befores[skill] = run_dir / "before" / skill
            be.write_package(befores[skill], files)
            baseline[skill] = be.validate(tree, files, BACKEND_PLATFORM)
        plan = estimate(befores)
        report = AI15Report(
            created=created,
            live=live,
            model=plan["model"],
            prompt=f"{PROMPT_ID} v{prompt.version}",
            prompt_sha256=prompt.sha256,
            backend_commit=commit,
            platform=BACKEND_PLATFORM,
            source=source,
            environment={
                "python": sys.version.split()[0],
                **{name: version(name) for name in ("pydantic", "jinja2", "pyyaml")},
            },
            rule=RULE,
            estimate=plan,
            budget_usd=budget_usd,
        )
        (run_dir / "manifest.json").write_text(
            json.dumps(asdict(report), indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        out(_plan_text(plan, baseline, commit, run_dir))
        if any(message is not None for message in baseline.values()):
            out("STOP: a compiled package fails Backend's validator before refinement.")
            return 1
        if not live:
            out("Plan only: no model call made. Add --live to run the refiner (paid).")
            return 0
        refused = live_guard(True, PROMPT_ID)
        if refused is not None:
            return refused
        rows, details, totals = _refine_all(tree, befores, run_dir, budget_usd, refine)
    raw = run_dir / "predictions.jsonl"
    raw.write_text(
        "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8", newline="\n"
    )
    lines = [convert_line(r, known_ids(repo, "HEAD")) for r in rows]
    (run_dir / "tracked.jsonl").write_text(canonical(lines), encoding="utf-8", newline="\n")
    scored = score(lines)
    report.packages, report.metrics = scored["packages"], scored["metrics"]
    report.verdict = scored["verdict"]
    report.details = details
    report.usage = asdict(totals)
    report.usage["cost_usd"] = round(totals.cost_usd, 4)
    stopped = [r["id"] for r in rows if error_class(r["error"]) == "budget"]
    report.stopped = f"the budget stopped {len(stopped)} package(s)" if stopped else None
    written = write_eval_report(
        f"ai15-verify-{created[:10]}",
        render_markdown(report),
        asdict(report),
        reports_dir=reports_dir,
        run_dir=run_dir,
    )
    out(f"{report.verdict}: {written.md}")
    return EXIT_CODES[report.verdict]


def _refine_all(
    tree: Path, befores: dict[str, Path], run_dir: Path, budget_usd: float | None, refine: Refine
) -> tuple[list[dict[str, Any]], dict[str, Any], UsageTotals]:
    rows: list[dict[str, Any]] = []
    details: dict[str, Any] = {}
    with _logging_calls(run_dir / "calls.jsonl"), skill_run(None, budget_usd=budget_usd) as spend:
        for skill, before in befores.items():
            after = run_dir / "after" / skill
            error: str | None = None
            try:
                code = refine(before, after, True)
            except Exception as exc:  # recorded by class (track.error_class), never its text
                code, error = 1, type(exc).__name__
            refined = code == 0 and after.is_dir()
            row: dict[str, Any] = {
                "record_type": "ai15_package",
                "set": "seed",
                "id": f"seed:{skill}/req-1",
                "md_files": len(_markdown_files(before)),
                "refined": refined,
                "refined_files": 0,
                "fallback_files": 0,
                "changed_files": 0,
                "baseline_valid": True,
                "package_valid": None,
                "structure_ok": None,
                "skeleton_ok": None,
                "error": error,
            }
            found: dict[str, Any] = {"refiner_exit": code}
            if refined:
                summary = json.loads(
                    after.with_name(f"{after.name}.ai15-refiner.json").read_text(encoding="utf-8")
                )
                structure = compare_packages(before, after, PLATFORM)
                shape = skeleton_errors(before, after)
                invalid = be.validate(tree, be.read_package(after), BACKEND_PLATFORM)
                row.update(
                    refined_files=len(summary["refined_files"]),
                    fallback_files=len(summary["fallback_files"]),
                    changed_files=_changed(before, after),
                    package_valid=invalid is None,
                    structure_ok=not structure,
                    skeleton_ok=not shape,
                )
                found.update(
                    fallback_files=summary["fallback_files"],
                    validator=invalid,
                    structure=structure,
                    skeleton=shape,
                )
            rows.append(row)
            details[skill] = found
        totals = spend.totals
    return rows, details, totals


def _plan_text(
    plan: dict[str, Any], baseline: dict[str, str | None], commit: str, run: Path
) -> str:
    lines = [f"Backend {commit[:12]}, compiled packages in {run / 'before'}"]
    for skill, info in plan["packages"].items():
        state = "passes" if baseline[skill] is None else f"FAILS: {baseline[skill]}"
        lines.append(
            f"  {skill}: {info['md_files']} Markdown files, {info['file_chars']:,} characters; "
            f"Backend validator {state}"
        )
    lines += [
        f"Model calls: {plan['calls']} (one per Markdown file); up to {plan['calls_high']} if "
        "every file needs its repair call",
        f"Estimated tokens: {plan['input_tokens']:,} in, {plan['output_tokens']:,} out "
        f"({plan['model']})",
        f"Estimated cost: expected ${plan['expected_usd']:.4f}, high ${plan['high_usd']:.4f}, "
        f"worst (most expensive fallback) ${plan['worst_usd']:.4f}",
    ]
    return "\n".join(lines)


# ------------------------------------------------------------------ Markdown


def _yes(value: Any) -> str:
    return {True: "yes", False: "**no**", None: "-"}.get(value, str(value))


def render_markdown(report: AI15Report) -> str:
    m = report.metrics
    lines = [
        f"# AI-15 verification (E19): {report.verdict}",
        "",
        f"- **Run:** {report.created}, {'live' if report.live else 'not live'}, "
        f"`{report.model}`, prompt `{report.prompt}` (sha256 `{report.prompt_sha256[:12]}`)",
        f"- **Backend:** `{report.backend_commit}`, `ClaudeCompiler` and "
        f'`validate_package(files, "{report.platform}")`; Python {report.environment["python"]}, '
        f"pydantic {report.environment['pydantic']}, Jinja2 {report.environment['jinja2']}, "
        f"PyYAML {report.environment['pyyaml']}",
        f"- **Source:** {report.source['entry']} (run `{report.source['run']}`, predictions "
        f"sha256 `{report.source['predictions_sha256'][:12]}`)",
        f"- **Rule (fixed before the run):** {report.rule}",
        "",
        "| Skill | Markdown files | Refined | Fell back | Changed | Validator before | "
        "Validator after | Package check | Skeleton check | Error | Result |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for skill, p in report.packages.items():
        lines.append(
            f"| {skill} | {p['md_files']} | {p['refined_files']} | {p['fallback_files']} | "
            f"{p['changed_files']} | {_yes(p['baseline_valid'])} | {_yes(p['package_valid'])} | "
            f"{_yes(p['structure_ok'])} | {_yes(p['skeleton_ok'])} | {p['error'] or '-'} | "
            f"{p['result']} |"
        )
    lines += [
        "",
        f"**Totals:** {m.get('passed', 0)} of {m.get('packages', 0)} packages passed, "
        f"{m.get('failed', 0)} failed; {m.get('refined_files', 0)} of {m.get('md_files', 0)} "
        f"Markdown files refined, {m.get('fallback_files', 0)} fell back, "
        f"{m.get('changed_files', 0)} changed.",
        "",
        f"**Cost:** ${report.usage.get('cost_usd', 0):.4f} in {report.usage.get('calls', 0)} "
        f"calls ({report.usage.get('errors', 0)} errors); estimate before the run: expected "
        f"${report.estimate['expected_usd']:.4f}, high ${report.estimate['high_usd']:.4f}; "
        f"budget {report.budget_usd if report.budget_usd is not None else 'none'}.",
    ]
    if report.stopped:
        lines += ["", f"**Stopped:** {report.stopped}."]
    failures = [
        (skill, kind, message)
        for skill, found in report.details.items()
        for kind in ("validator", "structure", "skeleton", "fallback_files")
        for message in (found.get(kind) if isinstance(found.get(kind), list) else [found.get(kind)])
        if message
    ]
    if failures:
        lines += ["", "## Failures and fallbacks, as measured", ""]
        lines += [f"- {skill}, {kind}: {message}" for skill, kind, message in failures]
    return "\n".join(lines) + "\n"


__all__ = ["AI15Report", "estimate", "render_markdown", "run", "score", "tracked_id"]
