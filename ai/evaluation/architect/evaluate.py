"""Measure the Skill Architect.

- AI-07 (the `all` set): >= 90% of the 103 test requests get a valid spec.
- AI-12 (the `seed` set): every seed skill gets a valid spec with sources: at least one
  reference and one source, and every source is the page of a passage the Architect retrieved.
- AI-13 (the `seed` set with --writers): every reference gets a file, 0 uncited claims
  (evaluation/architect/writers.py).

A spec counts as valid when the Architect returns ok: it passed core.spec.validate_spec, AI-19's
check_spec and copied_text (no errors) within 3 attempts. Safety-guardrail compliance, identity
fidelity and source tracing are re-checked here independently of the Architect.

Every outcome is saved to the run folder as soon as it is known (evaluation/architect/runlog.py),
and the metrics are computed from what was saved, so a run that dies can be resumed without
paying again for the requests already done.

The run rules for live runs (decided 2026-11-26 by the AI Lead, before any live architect run,
the same as AI-05's plus a pause on outages; written into every report):
- budget: the calls run inside a cost budget; once the spend (all segments) reaches it, no
  further call is made and the run is STOPPED (it does not count).
- retry: a request that ends in a provider error is retried once, at the end of the segment.
- pause: after PAUSE_AFTER requests in a row end in a provider error, no new request starts;
  the run is PAUSED and is resumed later with --resume (the waiting requests have no outcome).
- validity: a complete run is INVALID when under 95% of a set's requests got a prediction.
With --writers, each request is the Architect and both writers: the budget covers the writers'
calls and a writer's provider failure (WriterUnavailable) is a provider error of the request.
"""

import hashlib
import os
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from core.agents import ArchitectResult, build_spec, required_guardrails
from core.agents.architect import GENERATE, GENERATE_CITED, REPAIR, REPAIR_CITED
from core.analysis import screen_and_analyze
from core.llm import load_config, load_prompt, skill_run
from evaluation.architect import writers as writer_eval
from evaluation.architect.data import GATE_SIZE, SEED_SET_SIZE, ArchitectItem, sources
from evaluation.architect.runlog import RunLog, git_head
from evaluation.common import Outcome, ReportFiles, run_all, write_eval_report

THRESHOLD = 0.90
PROMPTS = (GENERATE, REPAIR, GENERATE_CITED, REPAIR_CITED)
WRITER_PROMPTS = ("writers/references", "writers/triggers")

# The error names of a request the provider failed. ArchitectUnavailable wraps LLMUnavailable
# (all models failed, or rate limited locally) and DeadlineExceeded (a step deadline).
PROVIDER_ERRORS = frozenset(
    {
        "ArchitectUnavailable",
        "LLMUnavailable",
        "DeadlineExceeded",
        "TimeoutError",
        "WriterUnavailable",  # --writers: a writer's model call failed (AI-13/AI-14)
    }
)
BUDGET_STOP = "BudgetExceeded"  # a call refused by the run's cost budget
PAUSED = "ProviderPaused"  # a request not started because the run paused
PAUSE_AFTER = 5
MIN_PREDICTED = 0.95
RETRY_RULE = (
    "A request that ends in a provider error (no spec attempt came back) is retried ONCE, at the "
    "end of the run segment, with the same prompts and settings. If it fails again, it counts as "
    "not valid. (Decided 2026-11-26, before the first live architect run; as AI-05.)"
)
VALIDITY_RULE = (
    "A run is valid only if at least 95% of each set's requests got a prediction (valid or not) "
    "after the one retry. Otherwise it is INVALID: a provider failure, not a measurement of the "
    "prompt, and it is repeated with the same prompts and data. (Decided 2026-11-26; as AI-05.)"
)
PAUSE_RULE = (
    f"After {PAUSE_AFTER} requests in a row end in a provider error, no new request starts: the "
    "run is PAUSED and resumed later with --resume; requests that never started are run then. "
    "(Decided 2026-11-26, after the AI-05 gate run of 2026-11-24 lost 48 requests to an outage.)"
)

Build = Callable[[ArchitectItem], Awaitable[ArchitectResult]]
Result = Outcome[ArchitectItem, ArchitectResult]


class ProviderPaused(Exception):
    """A request not started: the run paused on a provider outage."""


def knowledge_source() -> dict[str, str]:
    """Which retriever gives the Architect its passages: AI-12's done-when is measured on the
    fixture passages (SKILLFORGE_RETRIEVER=fake) until DE's store holds the seed domains."""
    from core.knowledge.retrieval import BACKEND_ENV, FIXTURES_PATH

    backend = os.environ.get(BACKEND_ENV, "real").strip().lower()
    if backend != "fake":
        return {"backend": backend}
    raw = FIXTURES_PATH.read_bytes()
    return {
        "backend": "fake",
        "fixtures": f"passages.yaml {yaml.safe_load(raw)['version']}",
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


async def _build(item: ArchitectItem) -> ArchitectResult:
    return await build_spec(item.analyzed)


async def _build_end_to_end(item: ArchitectItem) -> ArchitectResult:
    """Run the real safety screen + analyzer first (answers skipped), then the Architect."""
    from core.analysis import Answer, answer_questions_safely

    analyzed = await screen_and_analyze(item.text)
    if analyzed.needs_clarification:
        skipped = [Answer(question_id=q.id) for q in analyzed.questions]
        analyzed = await answer_questions_safely(analyzed, skipped)
    return await build_spec(analyzed)


def _safety_ok(o: Result) -> bool:
    if o.result is None or o.result.spec is None:
        return False
    have = {(g.id, g.severity, g.category) for g in o.result.spec.guardrails}
    need = {(g["id"], g["severity"], g["category"]) for g in required_guardrails(o.item.analyzed)}
    return need <= have


def _identity_ok(o: Result) -> bool:
    if o.result is None or o.result.spec is None:
        return False
    spec, analyzed = o.result.spec, o.item.analyzed
    return spec.skill.kind == analyzed.kind and spec.skill.domain == analyzed.domain


def _has_sources(o: Result) -> bool:
    spec = o.result.spec if o.result is not None else None
    return spec is not None and bool(spec.sources) and bool(spec.knowledge.references)


def _sources_traced(o: Result) -> bool:
    """Every source in the spec is the page of a passage the Architect was given."""
    if o.result is None or o.result.spec is None:
        return False
    pages = {str(p.source_url) for p in o.result.passages}
    return all(str(s.url) in pages for s in o.result.spec.sources)


def knowledge_metrics(outcomes: Sequence[Result]) -> dict[str, Any]:
    """AI-12: how many valid specs cite retrieved knowledge, and whether it traces back."""
    valid = [o for o in outcomes if o.result is not None and o.result.ok]
    cited = [o for o in valid if _has_sources(o)]
    return {
        "with_passages": sum(1 for o in outcomes if o.result is not None and o.result.passages),
        "with_sources": len(cited),
        "with_sources_rate": _ratio(len(cited), len(outcomes)),
        "sources_traced": sum(_sources_traced(o) for o in cited),
        "without_sources": [o.item.id for o in valid if not _has_sources(o)],
    }


def compute_metrics(outcomes: Sequence[Result], *, writers: bool = False) -> dict[str, Any]:
    n = len(outcomes)
    valid = [o for o in outcomes if o.result is not None and o.result.ok]
    attempts = Counter(o.result.attempts for o in valid if o.result is not None)
    failed_codes: Counter[str] = Counter()
    for o in outcomes:
        if o.result is not None and not o.result.ok:
            failed_codes.update(i.code for i in o.result.issues)
    return {
        "n": n,
        "valid": len(valid),
        "valid_rate": _ratio(len(valid), n),
        "first_try_rate": _ratio(attempts.get(1, 0), n),
        "attempts": {str(k): v for k, v in sorted(attempts.items())},
        "failed": [o.item.id for o in outcomes if o.result is not None and not o.result.ok],
        "top_failure_codes": dict(failed_codes.most_common(10)),
        "safety_guardrails_ok": _ratio(sum(_safety_ok(o) for o in valid), len(valid)),
        "identity_ok": _ratio(sum(_identity_ok(o) for o in valid), len(valid)),
        "errors": dict(Counter(o.error for o in outcomes if o.error)),
        "knowledge": knowledge_metrics(outcomes),
        **(
            {"writers": writer_eval.writer_metrics(writer_eval.written_of(outcomes))}
            if writers
            else {}
        ),
    }


def gate_verdict(metrics: dict[str, Any], *, live: bool = True) -> dict[str, Any]:
    reasons = []
    if metrics["n"] != GATE_SIZE:
        reasons.append(f"the gate needs exactly {GATE_SIZE} requests, got {metrics['n']}")
    rate = metrics["valid_rate"]
    if rate is None or rate < THRESHOLD:
        shown = "n/a" if rate is None else f"{rate:.2f}"
        reasons.append(f"valid rate {shown} < {THRESHOLD:.2f}")
    # Only a live run can count for AI-07: a fake answers every request with one canned spec.
    return {"passed": not reasons, "counts": live, "threshold": THRESHOLD, "reasons": reasons}


def seed_verdict(metrics: dict[str, Any], *, live: bool = True) -> dict[str, Any]:
    """AI-12 done-when: all SEED_SET_SIZE seed skills generated with sources that trace to the
    retrieved passages. Only a live run counts (the fake answers with one canned spec)."""
    k = metrics["knowledge"]
    reasons = []
    if metrics["n"] != SEED_SET_SIZE:
        reasons.append(f"the seed set needs exactly {SEED_SET_SIZE} requests, got {metrics['n']}")
    if metrics["valid"] != metrics["n"]:
        reasons.append(f"{metrics['n'] - metrics['valid']} seed skills got no valid spec")
    if k["with_sources"] != metrics["n"]:
        reasons.append(f"{metrics['n'] - k['with_sources']} seed skills have no cited sources")
    if k["sources_traced"] != k["with_sources"]:
        reasons.append(f"{k['with_sources'] - k['sources_traced']} specs cite a page not retrieved")
    return {"passed": not reasons, "counts": live, "reasons": reasons}


@dataclass
class ArchitectReport:
    created: str  # when the run started (its manifest); a resumed run keeps it
    live: bool
    end_to_end: bool
    prompts: dict[str, int]
    model: str
    data_sources: list[dict[str, str]]
    sets: dict[str, dict[str, Any]] = field(default_factory=dict)
    gate: dict[str, Any] | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    segments: list[dict[str, Any]] = field(default_factory=list)  # one per process that ran
    missing: dict[str, int] = field(default_factory=dict)  # requests with no outcome, per set
    budget_usd: float | None = None
    stopped: str | None = None  # the budget stopped the last segment: the run does not count
    paused: str | None = None  # the last segment paused on a provider outage: resume it
    retry_rule: str | None = None  # RETRY_RULE when the run used it
    retries: list[dict[str, Any]] = field(default_factory=list)  # one row per retried request
    pause_rule: str = PAUSE_RULE
    validity_rule: str = VALIDITY_RULE
    invalid: str | None = None  # a complete run with under MIN_PREDICTED predicted
    provider_errors: list[dict[str, Any]] = field(default_factory=list)  # failed call attempts
    # AI-12/AI-13 (absent from older reports, which render as before):
    knowledge: dict[str, str] = field(default_factory=dict)  # the retriever the passages came from
    seed: dict[str, Any] | None = None  # AI-12's verdict, when the seed set ran
    writers: bool = False  # AI-13/AI-14 ran after each valid spec (--writers)
    references: dict[str, Any] | None = None  # AI-13's verdict (seed set + writers)
    spot_check: list[dict[str, Any]] = field(default_factory=list)  # claims to check by hand
    spot_check_rule: str | None = None  # writers.SPOT_CHECK_RULE, in every --writers report
    # The AI Lead's review of spot_check, recorded with `review-spot-check`: {"reviewer", "date",
    # "supported": [bool per claim, in order], "notes": {claim number: text}}.
    human_review: dict[str, Any] | None = None
    # AI-20: the writers' model, when they have their own role (absent from older reports, whose
    # writers ran on the Architect's model; they render as before).
    writer_model: str | None = None

    @property
    def passed(self) -> bool | None:
        verdicts = [v for v in (self.gate, self.seed, self.references) if v is not None]
        return None if not verdicts else all(bool(v["passed"]) for v in verdicts)


def manifest_for(
    sets: Mapping[str, Sequence[ArchitectItem]],
    *,
    label: str,
    live: bool,
    end_to_end: bool,
    writers: bool = False,
) -> dict[str, Any]:
    """What this run measures. A resumed run must match it (runlog.COMPARED)."""
    role = load_config().role(load_prompt(GENERATE).meta.model_role)
    prompts = PROMPTS + (WRITER_PROMPTS if writers else ())
    return {
        "label": label,
        "live": live,
        "end_to_end": end_to_end,
        "model": role.model,
        "fallbacks": list(role.fallbacks),
        **({"writer_model": _writer_model()} if writers else {}),
        "prompts": {
            p: {"version": load_prompt(p).version, "sha256": load_prompt(p).sha256} for p in prompts
        },
        "data_sources": sources(),
        "ids": {name: [i.id for i in items] for name, items in sets.items()},
        "knowledge": knowledge_source(),
        "writers": writers,
    }


def _writer_model() -> str:
    """The model the writers' prompts ask for (both use the same role)."""
    return load_config().role(load_prompt(WRITER_PROMPTS[0]).meta.model_role).model


def row_extra(o: Result) -> dict[str, Any]:
    """Per-request fields for re-scoring from an id-only tracked run (AI-25): the labels the
    request was built from, the issue codes in order, and the two checks made on valid specs.
    No text: the free-text issue messages stay in the run folder only."""
    a = o.item.analyzed
    r = o.result
    ok = r is not None and r.ok
    return {
        "expected": {"kind": a.kind, "domain_area": a.domain_area, "risk": a.risk},
        "codes": [i.code for i in r.issues] if r is not None and not r.ok else [],
        "safety_ok": _safety_ok(o) if ok else None,
        "identity_ok": _identity_ok(o) if ok else None,
        # AI-12/AI-13, as counts and booleans only (no text):
        "knowledge": {
            "passages": len(r.passages) if r is not None else 0,
            "has_sources": _has_sources(o) if ok else None,
            "sources_traced": _sources_traced(o) if ok and _has_sources(o) else None,
        },
        "writers": writer_eval.written_counts(getattr(r, "written", None)),
    }


@dataclass
class _Segment:
    """What happened in this process: for the stopped / paused verdicts."""

    pause_after: int
    streak: int = 0  # requests in a row that ended in a provider error
    paused: bool = False
    budget_refused: int = 0
    not_started: int = 0


async def run_eval(
    sets: Mapping[str, Sequence[ArchitectItem]],
    *,
    live: bool,
    run_dir: Path,
    label: str = "run",
    resume: bool = False,
    end_to_end: bool = False,
    concurrency: int = 2,
    build: Build | None = None,
    budget_usd: float | None = None,
    retry_errors: bool = False,
    pause_after: int = PAUSE_AFTER,
    writers: bool = False,
) -> tuple[ArchitectReport, dict[str, list[Result]]]:
    """Run every request that has no outcome yet in `run_dir`, saving each as it finishes, then
    score everything saved. `resume=False` makes a new run folder (it must not exist);
    `resume=True` continues one (runlog.RunLog.resume refuses a different measurement).

    With `budget_usd`, every call checks the spend of all segments so far (the call log) plus
    this one against it (core.llm.usage.skill_run). With `retry_errors`, RETRY_RULE applies at
    the end of the segment (not after a pause: the provider is down; the next resume does it).
    `pause_after` requests in a row with a provider error pause the run (PAUSE_RULE).
    With `writers`, AI-13/AI-14 run after each valid spec, in the same request."""
    build = build or (_build_end_to_end if end_to_end else _build)
    if writers:
        build = writer_eval.with_writers(build)
    manifest = manifest_for(sets, label=label, live=live, end_to_end=end_to_end, writers=writers)
    log = RunLog.resume(run_dir, manifest) if resume else RunLog.create(run_dir, manifest)
    seg = _Segment(pause_after=pause_after)
    started, ran = _now(), 0
    spent_before = log.calls_usage()["cost_usd"]
    try:
        with (
            log.logging_calls(),
            skill_run(None, spent_usd=spent_before, budget_usd=budget_usd),
        ):
            done = log.done()
            for name, items in sets.items():
                todo = [i for i in items if (name, i.id) not in done]
                ran += len(todo)
                await _run_requests(log, seg, name, todo, build, concurrency, attempt=1)
            if retry_errors and not seg.paused:
                for name, items in sets.items():
                    again = _to_retry(log, name, items)
                    await _run_requests(log, seg, name, again, build, concurrency, attempt=2)
    finally:  # also on Ctrl-C or a crash: the next resume sees what this process did
        log.add_segment(
            {
                "started": started,
                "ended": _now(),
                "git_head": git_head(),
                "resume": resume,
                "requests_run": ran,
                "budget_usd": budget_usd,
                "retry_errors": retry_errors,
                "paused": seg.paused,
                "budget_refused": seg.budget_refused,
            }
        )
    report = score(log, sets)
    report.budget_usd = budget_usd
    report.retry_rule = RETRY_RULE if retry_errors else None
    if seg.budget_refused:
        report.stopped = (
            f"the ${budget_usd} budget was used up; {seg.budget_refused} requests were not "
            "completed. This run does not count."
        )
    if seg.paused and seg.not_started:  # a pause with nothing left waiting changes nothing
        report.paused = (
            f"{seg.pause_after} requests in a row ended in a provider error; "
            f"{seg.not_started} requests or retries did not start. Resume the run later "
            "(--resume)."
        )
        report.invalid = None  # not a verdict yet: the waiting retries may still succeed
    _verdicts(report)
    return report, log.outcomes(sets)


async def _run_requests(
    log: RunLog,
    seg: _Segment,
    name: str,
    items: Sequence[ArchitectItem],
    build: Build,
    concurrency: int,
    *,
    attempt: int,
) -> None:
    usage_of: dict[str, dict[str, Any]] = {}

    async def tracked(item: ArchitectItem) -> ArchitectResult:
        if seg.paused:
            raise ProviderPaused
        # One skill_run per request (AI-20): its calls only (one task each), each CallRecord
        # carries the request id as `skill_run`, and the environment's per-skill budget applies
        # inside the run's own budget, as it will for one skill in production (AI-21).
        with skill_run(item.id) as run:
            try:
                return await build(item)
            finally:
                usage_of[item.id] = asdict(run.totals)

    def save(o: Result) -> None:
        if o.error == PAUSED:
            seg.not_started += 1
            return  # never started: no line, so a resume runs it
        if o.error == BUDGET_STOP:
            seg.budget_refused += 1
            return  # not completed: no line (its spend is in the call log), a resume runs it
        log.record(name, o, usage=usage_of.get(o.item.id, {}), extra=row_extra(o), attempt=attempt)
        seg.streak = seg.streak + 1 if o.error in PROVIDER_ERRORS else 0
        if seg.pause_after and seg.streak >= seg.pause_after:
            seg.paused = True

    await run_all(items, tracked, concurrency=concurrency, on_done=save)


def _to_retry(log: RunLog, name: str, items: Sequence[ArchitectItem]) -> list[ArchitectItem]:
    """RETRY_RULE: requests whose only line is a first try that ended in a provider error."""
    latest = log.latest()
    return [
        i
        for i in items
        if (row := latest.get((name, i.id))) is not None
        and row.get("try", 1) == 1
        and row.get("error") in PROVIDER_ERRORS
    ]


def score(log: RunLog, sets: Mapping[str, Sequence[ArchitectItem]]) -> ArchitectReport:
    """The report, from the run folder alone."""
    m = log.manifest
    calls = log.calls_usage()
    report = ArchitectReport(
        created=m["created"],
        live=m["live"],
        end_to_end=m["end_to_end"],
        prompts={p: int(v["version"]) for p, v in m["prompts"].items()},
        model=m["model"],
        data_sources=m["data_sources"],
        # The call log has every attempt, also of requests that never finished; an old run
        # folder without one falls back to the sum over the lines.
        usage=calls if calls["calls"] else log.usage(),
        segments=log.segments(),
        missing={name: len(ids) for name, ids in log.missing(sets).items() if ids},
        retries=_retries(log),
        provider_errors=log.provider_errors(),
        knowledge=m.get("knowledge") or {},
        writers=bool(m.get("writers")),
        spot_check_rule=writer_eval.SPOT_CHECK_RULE if m.get("writers") else None,
        writer_model=m.get("writer_model"),
    )
    outcomes = log.outcomes(sets)
    for name in sets:
        report.sets[name] = compute_metrics(outcomes[name], writers=report.writers)
    if report.writers:
        log.write_descriptions(outcomes)
        report.spot_check = writer_eval.spot_check(
            [o for rows in outcomes.values() for o in rows],
            {k: v for rows in outcomes.values() for k, v in writer_eval.written_of(rows).items()},
        )
    if not report.missing:
        report.invalid = _invalid(outcomes, sets)
    return report


def _verdicts(report: ArchitectReport) -> None:
    """Each verdict of the sets that ran; the run rules fail every one of them."""
    if "all" in report.sets:
        report.gate = gate_verdict(report.sets["all"], live=report.live)
    if "seed" in report.sets:
        report.seed = seed_verdict(report.sets["seed"], live=report.live)
        if report.writers:
            report.references = writer_eval.references_verdict(
                report.sets["seed"], live=report.live
            )
            report.references["reasons"] += writer_eval.spot_check_reasons(
                report.human_review, len(report.spot_check)
            )
    for verdict in (report.gate, report.seed, report.references):
        if verdict is None:
            continue
        reasons = verdict["reasons"]
        if report.missing:
            reasons.append(f"requests with no outcome: {sum(report.missing.values())} (resume)")
        if report.stopped:
            reasons.append("stopped by the cost budget")
        if report.paused:
            reasons.append("paused on a provider outage")
        if report.invalid:
            reasons.append("invalid run (validity rule): repeat it")
        verdict["passed"] = not reasons


def _invalid(
    outcomes: Mapping[str, Sequence[Result]], sets: Mapping[str, Sequence[ArchitectItem]]
) -> str | None:
    """VALIDITY_RULE: under 95% of a set's requests got a prediction (the Architect answered)."""
    bad = {}
    for name, items in sets.items():
        if not items:
            continue
        predicted = sum(o.result is not None for o in outcomes[name])
        if predicted / len(items) < MIN_PREDICTED:
            bad[name] = (len(items) - predicted, len(items))
    if not bad:
        return None
    counts = "; ".join(f"{name}: {k} of {n}" for name, (k, n) in bad.items())
    return (
        f"INVALID: provider failure (requests with no prediction, {counts}). "
        "Not a measurement of the prompt."
    )


def _retries(log: RunLog) -> list[dict[str, Any]]:
    """One row per retried request, from the run folder: its first error and how the retry
    ended (survives resume)."""
    first: dict[tuple[str, str], dict[str, Any]] = {}
    out = []
    for row in log.rows():
        key = (row["set"], row["id"])
        if row.get("try", 1) == 1:
            first[key] = row
        elif key in first:
            out.append(
                {
                    "set": row["set"],
                    "id": row["id"],
                    "first_error": first[key].get("error"),
                    "retry": row.get("error") or "ok",
                }
            )
    return out


def record_review(
    path: Path, *, reviewer: str, date: str, supported: Sequence[int], notes: Mapping[int, str]
) -> ArchitectReport:
    """Write the AI Lead's spot-check review into a --writers report (`supported`: the 1-based
    numbers of the sampled claims judged supported; every other one is judged not supported),
    recompute its verdicts and render its .md again from the .json, so the pair still match."""
    import json

    data = json.loads(path.read_text(encoding="utf-8"))
    run = data.pop("run")
    report = ArchitectReport(**data)
    n = len(report.spot_check)
    if not report.writers or not n:
        raise ValueError("this report has no spot-check to review")
    if any(not 1 <= k <= n for k in supported) or any(not 1 <= k <= n for k in notes):
        raise ValueError(f"claim numbers run from 1 to {n}")
    report.human_review = {
        "reviewer": reviewer,
        "date": date,
        "supported": [k in set(supported) for k in range(1, n + 1)],
        "notes": {str(k): v for k, v in sorted(notes.items())},
    }
    report.gate = report.seed = report.references = None
    _verdicts(report)
    path.write_text(
        json.dumps({**asdict(report), "run": run}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    path.with_suffix(".md").write_text(render_markdown(report), encoding="utf-8")
    return report


def write_report(
    report: ArchitectReport, *, label: str, reports_dir: Path, run_dir: Path
) -> ReportFiles:
    """The report goes to `reports_dir` as architect-<label>[-e2e]-<date>.md/.json, never
    overwriting an earlier one. The run's lines and specs are already in `run_dir`."""
    e2e = "-e2e" if report.end_to_end else ""
    return write_eval_report(
        f"architect-{label}{e2e}-{report.created[:10]}",
        render_markdown(report),
        asdict(report),
        reports_dir=reports_dir,
        run_dir=run_dir,
    )


def _writers_on(report: ArchitectReport) -> str:
    if report.writer_model is None or report.writer_model == report.model:
        return ""
    return f", writers `{report.writer_model}`"


def render_markdown(report: ArchitectReport) -> str:
    mode = "LIVE" if report.live else "fake (numbers are not meaningful)"
    if report.end_to_end:
        mode += ", end to end (real analyzer + safety screen first)"
    lines = []
    if report.invalid:
        lines += [f"**{report.invalid}**", ""]
    lines += [
        f"# Skill Architect evaluation, {report.created}",
        "",
        f"Mode: {mode}. Prompts {report.prompts}, model `{report.model}`{_writers_on(report)}.",
        "",
    ]
    if report.knowledge:  # AI-12 and later runs
        backend = report.knowledge.get("backend", "n/a")
        source = (
            f"fixture passages ({report.knowledge.get('fixtures')}, FakeRetriever)"
            if backend == "fake"
            else f"retriever `{backend}`"
        )
        lines += [
            f"Knowledge: {source}." + (" Writers: AI-13, AI-14." if report.writers else ""),
            "",
        ]
    if report.paused:
        lines += [f"**PAUSED: provider outage.** {report.paused}", ""]
    if report.stopped:
        lines += [f"**STOPPED: budget.** {report.stopped}", ""]
    if report.missing:
        counts = ", ".join(f"{name}: {n}" for name, n in report.missing.items())
        lines += [f"**INCOMPLETE: requests with no outcome ({counts}). Resume the run.**", ""]
    if len(report.segments) > 1:
        lines += [f"Run in {len(report.segments)} segments (resumed).", ""]
    lines += [f"**Validity rule:** {report.validity_rule}", ""]
    lines += [f"**Pause rule:** {report.pause_rule}", ""]
    if report.retry_rule:
        ok = sum(r["retry"] == "ok" for r in report.retries)
        lines += [
            f"**Retry rule (decided before this run):** {report.retry_rule}",
            "",
            f"Retried: {len(report.retries)}; succeeded on retry: {ok}; "
            f"still failed (counted not valid): {len(report.retries) - ok}.",
            "",
        ]
        if report.retries:
            lines += ["| set | id | first error | retry |", "|---|---|---|---|"]
            lines += [
                f"| {r['set']} | {r['id']} | {r['first_error']} | {r['retry']} |"
                for r in report.retries
            ]
            lines += [""]
    if report.gate is not None:
        verdict = "PASSED" if report.gate["passed"] else "FAILED"
        if not report.gate["counts"]:
            verdict += " (fake mode: does NOT count for AI-07)"
        lines += [f"**Gate (>= {THRESHOLD:.0%} valid specs on {GATE_SIZE} requests): {verdict}**"]
        lines += [f"- {r}" for r in report.gate["reasons"]] + [""]
    if report.seed is not None:
        verdict = "PASSED" if report.seed["passed"] else "FAILED"
        if not report.seed["counts"]:
            verdict += " (fake mode: does NOT count for AI-12)"
        lines += [f"**AI-12 (all {SEED_SET_SIZE} seed skills generated with sources): {verdict}**"]
        lines += [f"- {r}" for r in report.seed["reasons"]] + [""]
    if report.knowledge:
        lines += [
            "| Set | n | valid | first try | attempts | safety guardrails | with sources "
            "| errors |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for name, m in report.sets.items():
            lines.append(
                f"| {name} | {m['n']} | {_pct(m['valid_rate'])} | {_pct(m['first_try_rate'])} "
                f"| {m['attempts']} | {_pct(m['safety_guardrails_ok'])} "
                f"| {_pct(m['knowledge']['with_sources_rate'])} | {sum(m['errors'].values())} |"
            )
    else:  # reports from before AI-12 render exactly as they were written
        lines += ["| Set | n | valid | first try | attempts | safety guardrails | errors |"]
        lines += ["|---|---|---|---|---|---|---|"]
        for name, m in report.sets.items():
            lines.append(
                f"| {name} | {m['n']} | {_pct(m['valid_rate'])} | {_pct(m['first_try_rate'])} "
                f"| {m['attempts']} | {_pct(m['safety_guardrails_ok'])} "
                f"| {sum(m['errors'].values())} |"
            )
    if report.writers:
        lines += [""]
        if report.spot_check_rule:
            lines += [
                f"**Spot-check rule (decided before this run):** {report.spot_check_rule}",
                "",
            ]
        for m in report.sets.values():
            lines += writer_eval.render(
                report.references, m, report.spot_check, report.human_review
            )
    if report.provider_errors:
        lines += ["", "Failed call attempts (from the call log; no messages):", ""]
        lines += [
            "| error | HTTP status | provider | model link | count |",
            "|---|---|---|---|---|",
        ]
        lines += [
            f"| {e['error']} | {e['status']} | {e['provider'] or '-'} | {e['fallback']} "
            f"| {e['count']} |"
            for e in report.provider_errors
        ]
    u = report.usage
    budget = f" (budget ${report.budget_usd})" if report.budget_usd is not None else ""
    lines += [
        "",
        f"Usage: {u['calls']} calls, {u['input_tokens']} input / {u['output_tokens']} output "
        f"tokens, ${u['cost_usd']}{budget}.",
        "",
    ]
    return "\n".join(lines)


def exit_code(report: ArchitectReport) -> int:
    """0 passed (or no gate), 1 gate failed, 3 stopped by the budget, 4 invalid, 5 paused."""
    if report.paused:
        return 5
    if report.stopped:
        return 3
    if report.invalid:
        return 4
    return 0 if report.passed in (None, True) else 1


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0%}"
