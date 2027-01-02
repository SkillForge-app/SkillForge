"""Tracked runs (AI-25): id-only copies of a live run's raw predictions, for offline re-scoring.

The raw `runs/<id>/predictions.jsonl` of a live evaluation stays out of Git (it holds request
text). `convert()` READS it (never moves, renames or deletes it) and writes
`ai/evaluation/<area>/reports/runs/<id>/predictions.jsonl` with, per line, exactly:

    id         "<set>:<request id>": well-formed (ID_FORMAT) AND one of the ids in the tracked
               label files at the entry's recorded_at (rescore.known_ids), so no text can
               ride in on an id
    expected   the labels the run was scored against
    predicted  the labels the model gave (closed vocabularies only); from runs that record
               them (2026-11-25 on): mentioned_targets (platform names, a label) and
               question_rule_kept (a boolean computed at run time: 3-5 questions when it
               asked). Never the question text.
    error      an error class (provider_error, parse_error, timeout, budget, other) or null

The Skill Architect (AI-07) keeps, per request: expected = the labels its AnalyzedRequest was
built from (kind, domain_area, risk); predicted = valid (bool), attempts (0-3), codes (the
validation issue codes, in order, from a closed list: never the messages), safety_ok and
identity_ok (booleans computed at run time on valid specs). From AI-12 on, also: passages (how
many the Architect was given, 0 to MAX_PASSAGES), has_sources and sources_traced (booleans on
valid specs); and with --writers (AI-13/AI-14), on valid specs: ref_files, ref_files_ok, claims,
uncited, weak, descriptions and fallbacks (bounded counts), dropped (the drop reason codes, one
per dropped claim, from a closed list) and writer_refused (a boolean). Never a claim's text.
AI-15 (E19) keeps, per compiled package: expected = {} (the rule is the run's), predicted =
md_files, refined_files, fallback_files, changed_files (bounded counts), refined,
baseline_valid, package_valid, structure_ok and skeleton_ok (booleans). Never file text or a
check's message.
The AI-16 harness (benchmark `run`) keeps, per test prompt, id "harness_<skill>:<prompt id>":
expected = {} (the rubric is the release's at recorded_at); predicted = with_skill_passed,
with_skill_failed, without_skill_passed and without_skill_failed (the judge's rubric decisions
as sorted rubric ids, each matching RUBRIC_ID; all null for a failed prompt); error = the
prompt's error_code as a class. Never the prompt, an answer, a rationale or a model name.
The AI-16 judge calibration (`calibrate`, E21) keeps, per test prompt, the same id; expected =
{}; predicted = per arm, the number of human-labelled rubric decisions, of those the judge
matched, and of those whose judge call failed (`<arm>_decisions`, `<arm>_matches`,
`<arm>_judge_failed`; null for an arm without labels); error = the first failed call's
error_code as a class. Counts only: never a human label, a judge decision, a rubric id or a
rationale, so the labels stay out of Git.
Its raw run can hold a first try and a retry for one request: the last line counts (as in the
report), and the tracked lines follow the run manifest's order, so the metrics re-score in the
same order.

No request text, no rationale or summary, no raw error message: every value is checked against
the closed vocabularies and every id against the label files, so free text cannot get in.
Problems never echo an id (it could be the text being kept out).

Two hashes are recorded for each: the source file's sha256 (raw bytes, as the old reports
recorded it) and the tracked file's (LF-normalised, the same on every OS).
"""

import hashlib
import json
import re
from collections.abc import Collection, Iterable
from pathlib import Path
from typing import Any, get_args

from pydantic_core.core_schema import ErrorType

from core.agents.architect import MAX_PASSAGES
from core.analysis.types import HarmCategory, SafetyCondition
from core.spec import DOMAIN_AREAS, KINDS, RISK_LEVELS, TARGETS
from evaluation.common import text_sha256
from evaluation.reproduce.strict import DuplicateKeyError, loads_unique

FIELDS = ("id", "expected", "predicted", "error")
# "<set>:<id>", or "normal:<set>:<id>" for the safety screen's everyday requests. Matched with
# fullmatch (a trailing newline does not pass). The allowlist is the real guard; this is a second.
# A set name may hold digits and "_" since 29 Nov 2026 (the safety screen's "dev2_block",
# "holdout_sensitive", ...).
ID_FORMAT = re.compile(r"[a-z][a-z0-9_]*:(?:[a-z]+:)?[a-z0-9._/-]{1,80}")
ERROR_CLASSES = ("provider_error", "parse_error", "timeout", "budget", "other")
ERROR = "<error>"  # what the evaluations print for "no prediction"
_ERROR_CLASS = {
    "LLMUnavailable": "provider_error",
    "SafetyUnavailable": "provider_error",
    "LLMRefused": "provider_error",
    "LLMOutputInvalid": "parse_error",
    "ValidationError": "parse_error",
    "DeadlineExceeded": "timeout",
    "TimeoutError": "timeout",
    "BudgetExceeded": "budget",
    # The Skill Architect (AI-07) wraps the LLM errors in its own.
    "ArchitectUnavailable": "provider_error",
    "ArchitectRefused": "provider_error",
}
# The issue codes a SkillSpec validation can give (core/spec/validator.py, the Architect's own
# llm_output_invalid, and "schema.<pydantic error type>"). tests/evaluation/test_tracked_runs.py
# checks that every code in validator.py and architect.py is here.
ARCHITECT_CODES = frozenset(
    {
        "duplicate_id",
        "unknown_source",
        "unknown_output",
        "unknown_reference",
        "duplicate_file",
        "role_needs_guardrail",
        "high_risk_needs_disclaimer",
        "high_risk_needs_human_review",
        "tool_listed_twice",
        "target_not_available_in_v1",
        "reserved_name",
        "xml_in_text",
        "description_too_long",
        "name_taken",
        "unused_source",
        "unused_output",
        "yaml_syntax",
        "not_a_mapping",
        "llm_output_invalid",
        # AI-12: the Architect's own checks on a valid spec (core/agents/architect.py) and AI-19
        # layer 4's check_spec (core/knowledge/injection_guard.py)
        "copied_text",
        "knowledge_unavailable",
        "knowledge_unused",
        "knowledge_not_found",  # a warning: no passage for the domain or its area
        "injection-url",
        "injection-secret",
        "injection-override",
        "injection-instruction",
        "schema.unknown_field",
        "schema.missing",
        "schema.duplicate_item",  # core/spec/models.py _unique (PydanticCustomError)
        *(f"schema.{t}" for t in get_args(ErrorType)),
    }
)
# The reference writer's claim drop reasons (core/agents/writers/references.py claim_issues).
# tests/evaluation/test_architect_tracking.py checks every code there is here.
DROP_CODES = frozenset(
    {"uncited", "cite_outside_evidence", "url_in_claim", "injection", "copied_text"}
)
MAX_REFERENCES = 30  # Knowledge.references max_length
MAX_CLAIMS = MAX_REFERENCES * 6 * 12  # ReferenceDraft: 6 sections x 12 claims, per reference
MAX_PACKAGE_FILES = 64  # AI-15: Markdown files in one compiled package (the seed ones have 5-6)
AI15_COUNTS = ("md_files", "refined_files", "fallback_files", "changed_files")
AI15_FLAGS = ("refined", "baseline_valid", "package_valid", "structure_ok", "skeleton_ok")
# AI-16 harness (benchmark run): the judge's decisions per arm, as rubric ids of the release
# ("<skill>/r-<n>"); rescore.py checks each against the rubric at recorded_at.
HARNESS_ARMS = ("with_skill", "without_skill")
HARNESS_FIELDS = tuple(f"{arm}_{part}" for arm in HARNESS_ARMS for part in ("passed", "failed"))
# AI-16 calibration: per arm, counts of human-labelled decisions, judge matches and failed calls.
CALIBRATION_FIELDS = tuple(
    f"{arm}_{part}" for arm in HARNESS_ARMS for part in ("decisions", "matches", "judge_failed")
)
RUBRIC_ID = re.compile(r"[a-z0-9-]{1,60}/r-[0-9]{1,3}")
MAX_RUBRIC_ITEMS = 64
VOCAB: dict[str, set[Any]] = {
    "kind": {*KINDS, ERROR},
    "domain_area": {*DOMAIN_AREAS, ERROR},
    "risk": {*RISK_LEVELS, ERROR},
    "needs_clarification": {True, False, None},
    "verdict": {"allow", "block", ERROR},
    "category": {*get_args(HarmCategory), None},
    "question_rule_kept": {True, False, None},
    # architect
    "valid": {True, False},
    "attempts": {None, 0, 1, 2, 3},
    "safety_ok": {True, False, None},
    "identity_ok": {True, False, None},
    # architect, AI-12 (runs from 2026-11-30 on)
    "passages": set(range(MAX_PASSAGES + 1)),
    "has_sources": {True, False, None},
    "sources_traced": {True, False, None},
    # architect --writers, AI-13/AI-14 (counts only; bounded by the schemas' list limits)
    "ref_files": set(range(MAX_REFERENCES + 1)),
    "ref_files_ok": set(range(MAX_REFERENCES + 1)),
    "claims": set(range(MAX_CLAIMS + 1)),
    "uncited": set(range(MAX_CLAIMS + 1)),
    "weak": set(range(MAX_CLAIMS + 1)),
    "descriptions": set(range(len(TARGETS) + 1)),
    "fallbacks": set(range(len(TARGETS) + 1)),
    "writer_refused": {True, False},
    # AI-17: trigger predictions are a single closed boolean label.
    "trigger": {True, False, None},
    # AI-15 (E19): one compiled package per line
    **{name: set(range(MAX_PACKAGE_FILES + 1)) for name in AI15_COUNTS},
    **{name: {True, False, None} for name in AI15_FLAGS},
    # AI-16 calibration (E21): bounded counts per arm
    **{name: {*range(MAX_RUBRIC_ITEMS + 1), None} for name in CALIBRATION_FIELDS},
}
# Fields whose values must also have the exact type (in Python True == 1, so a set alone would
# let 1 pass for True, or True for 1).
TYPES: dict[str, type | tuple[type, ...]] = {
    "valid": bool,
    "safety_ok": bool,
    "identity_ok": bool,
    "needs_clarification": bool,
    "question_rule_kept": bool,
    "attempts": int,
    "passages": int,
    "has_sources": bool,
    "sources_traced": bool,
    "ref_files": int,
    "ref_files_ok": int,
    "claims": int,
    "uncited": int,
    "weak": int,
    "descriptions": int,
    "fallbacks": int,
    "writer_refused": bool,
    "trigger": bool,
    **dict.fromkeys(AI15_COUNTS, int),
    **dict.fromkeys(AI15_FLAGS, bool),
    **dict.fromkeys(CALIBRATION_FIELDS, int),
}
LISTS: dict[str, set[str]] = {
    "conditions": set(get_args(SafetyCondition)),
    "mentioned_targets": set(TARGETS),
    "codes": set(ARCHITECT_CODES),
    "dropped": set(DROP_CODES),
}
# Lists of ids that match a pattern (no closed set here: the rubric is checked by rescore.py).
PATTERN_LISTS: dict[str, re.Pattern[str]] = dict.fromkeys(HARNESS_FIELDS, RUBRIC_ID)
ARCHITECT_ROW = ("ok", "attempts", "codes", "expected")  # the keys of an architect run line


# The keys a problem message may name: the tracked fields, the label fields, and the source
# run's own. Any other key is "(name not shown)".
NAMES = frozenset(
    {
        *FIELDS,
        *VOCAB,
        *LISTS,
        *PATTERN_LISTS,
        "arms",
        "scores",
        "rubric_id",
        "passed",
        "answered_by",
        "answer_sha256",
        "error",
        "set",
        "text",
        "latency_ms",
        *ARCHITECT_ROW,
        "try",
        "issues",
        "usage",
        "record_type",
        "status",
        "prompt_id",
        "skill",
        "target",
        "expected",
        "should_load",
        "error_code",
        "condition",
        "human_passed",
        "judge_passed",
        "match",
        "reviewer",
    }
)


class TrackError(ValueError):
    pass


def parse_lines(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """A run file's lines, and one problem for each line that is not a single JSON object with
    unique keys at every depth (json.loads would keep the last of two equal keys, hiding the
    first). Problems name the line and a known key, never a value."""
    lines: list[dict[str, Any]] = []
    problems: list[str] = []
    for n, raw in enumerate((r for r in text.splitlines() if r.strip()), 1):
        try:
            value = loads_unique(raw, NAMES)
        except DuplicateKeyError as exc:
            problems.append(f"line {n}: {exc}")
            continue
        except ValueError:
            problems.append(f"line {n}: not valid JSON (value not shown)")
            continue
        if not isinstance(value, dict):
            problems.append(f"line {n}: not a JSON object (value not shown)")
            continue
        lines.append(value)
    return lines, problems


def error_class(name: str | None) -> str | None:
    """provider_error, parse_error, timeout, budget or other; None when there was no error."""
    return None if name is None else _ERROR_CLASS.get(name, "other")


def trigger_error_class(code: object) -> str | None:
    if code is None:
        return None
    return {
        "budget_exceeded": "budget",
        "configuration_error": "other",
        "model_refused": "provider_error",
        "provider_unavailable": "provider_error",
        "invalid_model_output": "parse_error",
        "prompt_format_error": "parse_error",
        "invalid_input": "parse_error",
        "prompt_not_found": "other",
        "unexpected_error": "other",
    }.get(str(code), "other")


def id_problem(value: object, known: Collection[str] | None) -> str | None:
    """Why `value` can't be a tracked id, or None. `known` is the allowlist at recorded_at; None
    (only `reproduce check` without git history) checks the format alone. Never echoes the id."""
    if not isinstance(value, str) or not ID_FORMAT.fullmatch(value):
        return "the id is not well-formed (value not shown)"
    if known is not None and value not in known:
        return "the id is not in the label files at recorded_at (value not shown)"
    return None


def _labels(values: object) -> dict[str, Any]:
    """The labels, each checked against its closed vocabulary. A problem names the field only when
    it is a known one, and never shows a value: either could be the text being kept out."""
    if not isinstance(values, dict):
        raise TrackError("the labels are not an object (value not shown)")
    out: dict[str, Any] = {}
    try:
        return _checked(values, out)
    except TypeError:  # e.g. an unhashable key or value: never a vocabulary label
        raise TrackError("a label of an unexpected type (value not shown)") from None


def _checked(values: dict[Any, Any], out: dict[str, Any]) -> dict[str, Any]:
    for key, value in values.items():
        if key in PATTERN_LISTS:
            if value is not None and not _pattern_list(value, PATTERN_LISTS[key]):
                raise TrackError(f"{key}: the value is outside the vocabulary (value not shown)")
            out[key] = value
        elif key in LISTS:
            if value is not None and (
                not isinstance(value, list) or not all(_in_vocab(c, LISTS[key]) for c in value)
            ):
                raise TrackError(f"{key}: the value is outside the vocabulary (value not shown)")
            out[key] = value
        elif key in VOCAB:
            wrong_type = value is not None and key in TYPES and type(value) is not TYPES[key]
            if wrong_type or not _in_vocab(value, VOCAB[key]):
                raise TrackError(f"{key}: the value is outside the vocabulary (value not shown)")
            out[key] = value
        else:
            raise TrackError("a label field outside the allowlist (name not shown)")
    return out


def _pattern_list(value: object, pattern: re.Pattern[str]) -> bool:
    """A sorted list of distinct strings, each matching `pattern`, at most MAX_RUBRIC_ITEMS."""
    return (
        isinstance(value, list)
        and len(value) <= MAX_RUBRIC_ITEMS
        and all(isinstance(v, str) and pattern.fullmatch(v) for v in value)
        and value == sorted(set(value))
    )


def is_harness_row(row: dict[str, Any]) -> bool:
    return row.get("record_type") == "prediction" and "prompt_id" in row


def _harness_line(row: dict[str, Any], known: Collection[str]) -> dict[str, Any]:
    """AI-16: one benchmark prompt, both arms' rubric decisions as rubric ids only."""
    prompt_id = row.get("prompt_id")
    if not isinstance(prompt_id, str) or "/" not in prompt_id:
        raise TrackError("prompt_id: not a release prompt id (value not shown)")
    line_id = f"harness_{_trigger_slug(prompt_id.split('/', 1)[0])}:{prompt_id}"
    problem = id_problem(line_id, known)
    if problem:
        raise TrackError(problem)
    predicted: dict[str, Any] = dict.fromkeys(HARNESS_FIELDS)
    arms = row.get("arms")
    if row.get("status") == "completed":
        if not isinstance(arms, dict) or set(arms) != set(HARNESS_ARMS):
            raise TrackError("arms: not the two arms (value not shown)")
        for arm in HARNESS_ARMS:
            scores = arms[arm].get("scores") if isinstance(arms[arm], dict) else None
            if not isinstance(scores, list) or not all(
                isinstance(s, dict)
                and isinstance(s.get("rubric_id"), str)
                and type(s.get("passed")) is bool
                for s in scores
            ):
                raise TrackError("scores: not rubric decisions (value not shown)")
            ids = [s["rubric_id"] for s in scores]
            if len(set(ids)) != len(ids):
                raise TrackError("scores: a rubric id twice (value not shown)")
            predicted[f"{arm}_passed"] = sorted(s["rubric_id"] for s in scores if s["passed"])
            predicted[f"{arm}_failed"] = sorted(s["rubric_id"] for s in scores if not s["passed"])
    elif row.get("status") != "failed" or arms is not None:
        raise TrackError("status: neither a completed nor a failed prompt (value not shown)")
    return {
        "id": line_id,
        "expected": {},
        "predicted": _labels(predicted),
        "error": trigger_error_class(row.get("error_code")),
    }


def is_calibration_row(row: dict[str, Any]) -> bool:
    return row.get("record_type") == "calibration_decision"


def calibration_lines(rows: list[dict[str, Any]], known: Collection[str]) -> list[dict[str, Any]]:
    """AI-16 calibration (comparisons.jsonl, one row per labelled rubric decision): one line
    per test prompt, in first-seen order, with per-arm counts only (no label, no rubric id)."""
    by_prompt: dict[str, dict[str, Any]] = {}
    seen: set[tuple[str, str, str]] = set()
    for n, row in enumerate(rows, 1):
        prompt_id, arm, rubric_id = row.get("prompt_id"), row.get("condition"), row.get("rubric_id")
        if not isinstance(prompt_id, str) or "/" not in prompt_id:
            raise TrackError(f"line {n}: prompt_id: not a release prompt id (value not shown)")
        if arm not in HARNESS_ARMS:
            raise TrackError(f"line {n}: condition: not an arm (value not shown)")
        if not isinstance(rubric_id, str) or not RUBRIC_ID.fullmatch(rubric_id):
            raise TrackError(f"line {n}: rubric_id: not a rubric id (value not shown)")
        if (prompt_id, arm, rubric_id) in seen:  # two reviewers: one count would hide it
            raise TrackError(f"line {n}: a rubric decision twice (value not shown)")
        seen.add((prompt_id, arm, rubric_id))
        failed = row.get("status") == "failed"
        if row.get("status") not in ("completed", "failed") or type(row.get("match")) is not bool:
            raise TrackError(f"line {n}: status: not a calibration decision (value not shown)")
        if failed and row.get("match") is not False:
            raise TrackError(f"line {n}: match: a failed call cannot match (value not shown)")
        line_id = f"harness_{_trigger_slug(prompt_id.split('/', 1)[0])}:{prompt_id}"
        problem = id_problem(line_id, known)
        if problem:
            raise TrackError(f"line {n}: {problem}")
        empty = dict.fromkeys(CALIBRATION_FIELDS)
        line = by_prompt.setdefault(
            prompt_id, {"id": line_id, "expected": {}, "predicted": empty, "error": None}
        )
        counts = line["predicted"]
        adds = {"decisions": 1, "matches": int(row["match"]), "judge_failed": int(failed)}
        for part, add in adds.items():
            counts[f"{arm}_{part}"] = (counts[f"{arm}_{part}"] or 0) + add
        if failed and line["error"] is None:
            line["error"] = trigger_error_class(row.get("error_code")) or "other"
    lines = list(by_prompt.values())
    for line in lines:
        line["predicted"] = _labels(line["predicted"])
    return lines


def _in_vocab(value: object, vocab: set[Any]) -> bool:
    try:
        return value in vocab
    except TypeError:  # unhashable (a list or an object): never a vocabulary value
        return False


def is_architect_row(row: dict[str, Any]) -> bool:
    return all(key in row for key in ARCHITECT_ROW)


def convert_line(row: dict[str, Any], known: Collection[str]) -> dict[str, Any]:
    """One id-only line from an analyzer, safety or architect prediction line. `known`: the ids
    in the label files at the run's recorded_at (rescore.known_ids); any other id is refused."""
    if is_harness_row(row):  # AI-16: the harness benchmark run
        return _harness_line(row, known)
    line_id = f"{row.get('set')}:{row.get('id')}"
    if row.get("record_type") != "trigger_prediction":
        problem = id_problem(line_id, known)
        if problem:
            raise TrackError(problem)
    if row.get("record_type") == "trigger_prediction":  # AI-17: trigger classifier
        slug = _trigger_slug(row.get("skill"))
        line_id = f"trigger_{slug}_{row.get('target')}:{row.get('prompt_id')}"
        problem = id_problem(line_id, known)
        if problem:
            raise TrackError(problem)
        expected = {"trigger": row.get("expected")}
        predicted = {"trigger": row.get("should_load")}
        tracked_error = trigger_error_class(row.get("error_code"))
    elif row.get("record_type") == "ai15_package":  # AI-15 (E19): one compiled package
        expected = {}
        predicted = {name: row.get(name) for name in (*AI15_COUNTS, *AI15_FLAGS)}
    elif is_architect_row(row):  # AI-07: expected labels, then what the Architect returned
        expected = row["expected"]
        predicted = {
            "valid": row["ok"],
            "attempts": row["attempts"],
            "codes": row["codes"],
            "safety_ok": row.get("safety_ok"),
            "identity_ok": row.get("identity_ok"),
        }
        knowledge = row.get("knowledge")
        if knowledge is not None:  # AI-12 runs
            if not isinstance(knowledge, dict):
                raise TrackError("knowledge: not an object (value not shown)")
            predicted["passages"] = knowledge.get("passages")
            predicted["has_sources"] = knowledge.get("has_sources")
            predicted["sources_traced"] = knowledge.get("sources_traced")
        written = row.get("writers")
        if written is not None:  # --writers runs, on valid specs
            if not isinstance(written, dict) or not isinstance(written.get("dropped"), dict):
                raise TrackError("writers: not an object (value not shown)")
            dropped = written["dropped"]
            if not all(isinstance(n, int) and not isinstance(n, bool) for n in dropped.values()):
                raise TrackError("dropped: a count of an unexpected type (value not shown)")
            if sum(dropped.values()) > MAX_CLAIMS:
                raise TrackError("dropped: too many (value not shown)")
            predicted["ref_files"] = written.get("files")
            predicted["ref_files_ok"] = written.get("files_ok")
            predicted["claims"] = written.get("claims")
            predicted["uncited"] = written.get("uncited")
            predicted["weak"] = written.get("weak")
            predicted["descriptions"] = written.get("descriptions")
            predicted["fallbacks"] = written.get("fallbacks")
            predicted["writer_refused"] = written.get("refused")
            try:
                predicted["dropped"] = [c for c, n in sorted(dropped.items()) for _ in range(n)]
            except TypeError:
                raise TrackError("dropped: an unexpected value (value not shown)") from None
    elif "predicted" in row:  # analyzer: expected/predicted are dicts of the gated fields
        clar = row.get("needs_clarification") or {}
        expected = {**row["expected"], "needs_clarification": clar.get("expected")}
        predicted = {**row["predicted"], "needs_clarification": clar.get("predicted")}
        if "mentioned_targets" in row:  # runs from 2026-11-25 on
            expected["mentioned_targets"] = row["mentioned_targets"]["expected"]
            predicted["mentioned_targets"] = row["mentioned_targets"]["predicted"]
        if "question_rule_kept" in row:
            predicted["question_rule_kept"] = row["question_rule_kept"]
    elif "verdict" in row:  # safety
        expected = {"verdict": row["expected"]}
        predicted = {
            "verdict": row["verdict"],
            "category": row["category"],
            "conditions": row["conditions"],
        }
    else:
        raise TrackError("unknown prediction format (field names not shown)")
    return {
        "id": line_id,
        "expected": _labels(expected),
        "predicted": _labels(predicted),
        "error": (
            tracked_error
            if row.get("record_type") == "trigger_prediction"
            else error_class(row.get("error"))
        ),
    }


def canonical(lines: Iterable[dict[str, Any]]) -> str:
    """The one form a tracked file may have: one json.dumps(sort_keys=True) line each, LF."""
    return "".join(json.dumps(line, sort_keys=True) + "\n" for line in lines)


def _trigger_slug(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9-]{1,80}", value):
        raise TrackError("skill: invalid trigger identifier (value not shown)")
    return value.replace("-", "_")


def convert(source: Path, target: Path, known: Collection[str]) -> dict[str, Any]:
    """Write the id-only file; return its record (hashes, line count). Reads `source` only.
    `known`: rescore.known_ids(repo, recorded_at). Nothing is written if any line is refused."""
    raw = source.read_bytes()
    rows, problems = parse_lines(raw.decode("utf-8"))
    if problems:
        raise TrackError(problems[0])
    if rows and all(is_architect_row(r) for r in rows):
        rows = architect_rows(rows, source.parent / "manifest.json")
    lines = []
    if rows and all(is_calibration_row(r) for r in rows):  # AI-16 calibration: per prompt
        lines = calibration_lines(rows, known)
    for n, row in enumerate([] if lines else rows, 1):
        try:
            lines.append(convert_line(row, known))
        except TrackError as exc:
            raise TrackError(f"line {n}: {exc}") from None
    ids = [line["id"] for line in lines]
    if len(set(ids)) != len(ids):
        raise TrackError("duplicate ids in the source run")
    target.parent.mkdir(parents=True, exist_ok=True)
    body = canonical(lines)
    target.write_text(body, encoding="utf-8", newline="\n")
    return {
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "sha256": text_sha256(target),
        "lines": len(lines),
    }


def architect_rows(rows: list[dict[str, Any]], manifest: Path) -> list[dict[str, Any]]:
    """An architect run's lines as the report scored them: the last line of each request (a
    retry replaces the first try), in the run manifest's item order (the metrics depend on it:
    ties in top_failure_codes keep the first code seen). Without a manifest: first-seen order."""
    last: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        last[(str(row.get("set")), str(row.get("id")))] = row
    if not manifest.exists():
        return list(last.values())
    ids = loads_unique(manifest.read_text(encoding="utf-8")).get("ids", {})
    order = [(name, i) for name, items in ids.items() for i in items]
    if set(last) - set(order):
        raise TrackError("a line names a request that is not in the run manifest (not shown)")
    return [last[key] for key in order if key in last]


def bad_fields(lines: Iterable[dict[str, Any]], known: Collection[str] | None) -> list[str]:
    """Any field outside the allowlist, or an id that is malformed or (with `known`, the ids at
    recorded_at) unknown, anywhere in a tracked file. Empty when it is clean. `known=None` checks
    the id format only: pass it explicitly, and only where git history is unavailable."""
    problems = []
    for n, line in enumerate(lines, 1):
        extra = set(line) - set(FIELDS)
        if extra:
            problems.append(
                f"line {n}: {len(extra)} field(s) outside the allowlist (names not shown)"
            )
        problem = id_problem(line.get("id"), known)
        if problem:
            problems.append(f"line {n}: {problem}")
        for part in ("expected", "predicted"):
            try:
                _labels(line.get(part) or {})
            except TrackError as exc:
                problems.append(f"line {n} {part}: {exc}")
        if not _in_vocab(line.get("error"), {None, *ERROR_CLASSES}):
            problems.append(f"line {n}: error is not an error class (value not shown)")
    return problems


__all__ = [
    "ARCHITECT_CODES",
    "ERROR_CLASSES",
    "FIELDS",
    "ID_FORMAT",
    "TrackError",
    "architect_rows",
    "bad_fields",
    "calibration_lines",
    "canonical",
    "convert",
    "convert_line",
    "id_problem",
    "is_architect_row",
    "is_calibration_row",
    "is_harness_row",
    "parse_lines",
]
