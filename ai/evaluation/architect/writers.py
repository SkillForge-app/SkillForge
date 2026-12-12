"""AI-13 and AI-14 in the Architect evaluation: `run --set seed --writers`.

After each valid spec the reference writer (AI-13) and the trigger writer (AI-14) run, in the
same request as the Architect (`with_writers`): one unit for the run rules, so the budget covers
the writers' calls, a provider failure of a writer (WriterUnavailable) is a provider error of the
request (retried once, counted towards a pause), and a resumed run never has half a request.
The run log saves each request's writer outputs as it finishes (written/<id>.json, and the
files under references/<id>/), never into Git; the report gets their counts, the AI-13 verdict
and a human spot-check list.

AI-13 verdict (done-when "no uncited claims in reference files"): all 10 seed specs valid, a
file for every reference, 0 uncited claims, and the human spot-check (SPOT_CHECK_RULE): at least
SPOT_CHECK_PASS of the SPOT_CHECK_SIZE sampled claims judged supported. Until the review is
recorded (`review-spot-check`) the verdict is pending, so not passed. The weakly-supported rate is
reported with no gate. A fake run never counts.
"""

import asyncio
import dataclasses
import random
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from core.agents import ArchitectResult
from core.agents.writers import (
    Claim,
    Descriptions,
    ReferenceFile,
    WriterRefused,
    describe,
    summarise,
    write_references,
)
from core.agents.writers.support import SUPPORT_THRESHOLD
from core.spec import Issue
from evaluation.architect.data import SEED_SET_SIZE, ArchitectItem
from evaluation.common import Outcome

SPOT_CHECK_SIZE = 10
SPOT_CHECK_SEED = 20261119
SPOT_CHECK_PASS = 9
SPOT_CHECK_RULE = (
    f"AI-13 is met only if, besides the automatic checks, the AI Lead judges at least "
    f"{SPOT_CHECK_PASS} of the {SPOT_CHECK_SIZE} sampled claims supported: the cited chunk text "
    "states the claim or directly implies it. (Decided 2026-11-30, before the live seed run.)"
)

Result = Outcome[ArchitectItem, ArchitectResult]


@dataclass(frozen=True)
class Written:
    files: list[ReferenceFile] = field(default_factory=list)
    descriptions: Descriptions | None = None
    refused: str | None = None  # a writer refused (WriterRefused): its outputs are missing


@dataclass(frozen=True)
class DesignedResult(ArchitectResult):
    """The Architect's result plus, with --writers, what the writers made of its spec."""

    written: Written | None = None


def written_of(outcomes: Sequence[Result]) -> dict[str, Written]:
    """{item id: Written} for the requests the writers ran on."""
    out = {}
    for o in outcomes:
        r = o.result
        if isinstance(r, DesignedResult) and r.written is not None:
            out[o.item.id] = r.written
    return out


async def write_for(result: ArchitectResult) -> Written | None:
    """Both writers for one valid spec (None when the spec is not valid). WriterUnavailable is
    raised: the provider failed, and the run rules retry the whole request."""
    if not result.ok or result.spec is None:
        return None
    # Both writers at once (AI-20, latency): the descriptions need only the spec. The outcome is
    # decided as one after the other: the references first, then the triggers.
    files, descriptions = await asyncio.gather(
        write_references(result.spec, result.passages, result.evidence),
        describe(result.spec),
        return_exceptions=True,
    )
    if isinstance(files, WriterRefused):
        return Written(refused="references")
    if isinstance(files, BaseException):
        raise files
    if isinstance(descriptions, WriterRefused):
        return Written(files, refused="triggers")
    if isinstance(descriptions, BaseException):
        raise descriptions
    return Written(files, descriptions)


Build = Callable[[ArchitectItem], Awaitable[ArchitectResult]]


def designed(result: ArchitectResult, written: Written | None) -> DesignedResult:
    fields = {f.name: getattr(result, f.name) for f in dataclasses.fields(ArchitectResult)}
    return DesignedResult(**fields, written=written)


def with_writers(build: Build) -> Build:
    """`build`, then both writers on its spec, as one request."""

    async def run(item: ArchitectItem) -> ArchitectResult:
        result = await build(item)
        return designed(result, await write_for(result))

    return run


# ------------------------------------------------------------------ run folder (de)serialising


def _issue(issue: Issue) -> dict[str, str]:
    return {
        "path": issue.path,
        "code": issue.code,
        "message": issue.message,
        "severity": issue.severity,
    }


def written_to_json(written: Written) -> dict[str, Any]:
    d = written.descriptions
    descriptions = None
    if d is not None:
        descriptions = {
            "by_target": d.by_target,
            "fallback": list(d.fallback),
            "calls": d.calls,
            "issues": [_issue(i) for i in d.issues],
        }
    files = [
        {
            "reference_id": f.reference_id,
            "path": f.path,
            "title": f.title,
            "markdown": f.markdown,
            "claims": [dataclasses.asdict(c) for c in f.claims],
            "dropped": [_issue(i) for i in f.dropped],
            "calls": f.calls,
            "issues": [_issue(i) for i in f.issues],
        }
        for f in written.files
    ]
    return {"files": files, "descriptions": descriptions, "refused": written.refused}


def written_from_json(data: Mapping[str, Any]) -> Written:
    files = [
        ReferenceFile(
            reference_id=f["reference_id"],
            path=f["path"],
            title=f["title"],
            markdown=f["markdown"],
            claims=tuple(
                Claim(c["section"], c["text"], tuple(c["chunk_ids"]), c["support"], c["weak"])
                for c in f["claims"]
            ),
            dropped=tuple(Issue(**i) for i in f["dropped"]),
            calls=f["calls"],
            issues=tuple(Issue(**i) for i in f["issues"]),
        )
        for f in data["files"]
    ]
    d = data.get("descriptions")
    descriptions = None
    if d is not None:
        descriptions = Descriptions(
            dict(d["by_target"]),
            tuple(d["fallback"]),
            d["calls"],
            tuple(Issue(**i) for i in d["issues"]),
        )
    return Written(files, descriptions, data.get("refused"))


def written_counts(written: Written | None) -> dict[str, Any] | None:
    """The writer outputs of one request as counts only, for its id-only tracked line (AI-25):
    no claim, title or description text."""
    if written is None:
        return None
    s = summarise(written.files)
    d = written.descriptions
    dropped = Counter(i.code for f in written.files for i in f.dropped)
    return {
        "files": s.files,
        "files_ok": s.files_ok,
        "claims": s.claims,
        "uncited": s.uncited,
        "weak": s.weak,
        "dropped": dict(sorted(dropped.items())),
        "descriptions": len(d.by_target) if d is not None else 0,
        "fallbacks": len(d.fallback) if d is not None else 0,
        "refused": written.refused is not None,
    }


def writer_metrics(written: Mapping[str, Written]) -> dict[str, Any]:
    files = [f for w in written.values() for f in w.files]
    s = summarise(files)
    descriptions = [w.descriptions for w in written.values() if w.descriptions is not None]
    return {
        "specs_written": len(written),
        "refused": sorted(k for k, w in written.items() if w.refused),
        "reference_files": s.files,
        "reference_files_ok": s.files_ok,
        "claims": s.claims,
        "uncited_claims": s.uncited,
        "dropped_claims": sum(s.dropped.values()),
        "dropped_by_reason": s.dropped,
        "weakly_supported": s.weak,
        "weakly_supported_rate": s.weak_rate,
        "support_threshold": SUPPORT_THRESHOLD,
        "descriptions": sum(len(d.by_target) for d in descriptions),
        "description_fallbacks": sum(len(d.fallback) for d in descriptions),
    }


def references_verdict(metrics: dict[str, Any], *, live: bool) -> dict[str, Any]:
    """AI-13: all seed specs valid, every reference has a file, 0 uncited claims."""
    w = metrics["writers"]
    reasons = []
    if metrics["n"] != SEED_SET_SIZE or metrics["valid"] != metrics["n"]:
        reasons.append(f"{metrics['valid']} of {metrics['n']} seed specs are valid (need all 10)")
    if w["reference_files_ok"] != w["reference_files"]:
        missing = w["reference_files"] - w["reference_files_ok"]
        reasons.append(f"{missing} references have no file")
    if w["uncited_claims"]:
        reasons.append(f"{w['uncited_claims']} uncited claims (must be 0)")
    if w["refused"]:
        reasons.append(f"a writer refused on {len(w['refused'])} specs")
    if w["specs_written"] != metrics["valid"]:
        reasons.append(f"the writers ran on {w['specs_written']} of {metrics['valid']} valid specs")
    return {
        "passed": not reasons,
        "counts": live,
        "reasons": reasons,
        "weakly_supported_rate": w["weakly_supported_rate"],  # reported, not gated yet
    }


def spot_check_reasons(human_review: Mapping[str, Any] | None, sampled: int) -> list[str]:
    """Why the spot-check does not pass yet (SPOT_CHECK_RULE); empty when it passes."""
    if human_review is None:
        return ["the human spot-check is pending (review-spot-check)"]
    judged = list(human_review.get("supported") or [])
    if len(judged) != sampled or not all(isinstance(x, bool) for x in judged):
        return [f"the spot-check review must judge each of the {sampled} sampled claims"]
    if sampled < SPOT_CHECK_SIZE:
        return [f"only {sampled} claims could be sampled (need {SPOT_CHECK_SIZE})"]
    supported = sum(judged)
    if supported < SPOT_CHECK_PASS:
        return [f"spot-check: {supported} of {sampled} claims supported (need {SPOT_CHECK_PASS})"]
    return []


def spot_check(
    outcomes: Sequence[Result], written: Mapping[str, Written], *, n: int = SPOT_CHECK_SIZE
) -> list[dict[str, Any]]:
    """N random kept claims (fixed seed), each with the full text of the chunks it cites."""
    by_item = {o.item.id: o for o in outcomes}
    rows = []
    for item_id in sorted(written):
        r = by_item[item_id].result
        texts = {p.chunk_id: p.text for p in (r.passages if r else ())}
        for f in written[item_id].files:
            for c in f.claims:
                rows.append(
                    {
                        "request": item_id,
                        "file": f.path,
                        "claim": c.text,
                        "support": c.support,
                        "weak": c.weak,
                        "cited": [{"chunk_id": i, "text": texts.get(i, "")} for i in c.chunk_ids],
                    }
                )
    return random.Random(SPOT_CHECK_SEED).sample(rows, min(n, len(rows)))


def descriptions_file(written: Mapping[str, Written]) -> dict[str, Any]:
    """descriptions.json of a run folder: every request's descriptions, for review by hand."""
    return {
        item_id: {"by_target": w.descriptions.by_target, "fallback": list(w.descriptions.fallback)}
        for item_id, w in sorted(written.items())
        if w.descriptions is not None
    }


def render(
    references: dict[str, Any] | None,
    metrics: dict[str, Any],
    spot: Sequence[Any],
    human_review: Mapping[str, Any] | None = None,
) -> list[str]:
    lines = []
    if references is not None:
        verdict = "PASSED" if references["passed"] else "FAILED"
        if not references["counts"]:
            verdict += " (fake mode: does NOT count for AI-13)"
        lines += [f"**AI-13 (no uncited claims in the seed reference files): {verdict}**"]
        lines += [f"- {r}" for r in references["reasons"]] + [""]
    w = metrics.get("writers")
    if w:
        rate = w["weakly_supported_rate"]
        lines += [
            "| reference files (ok) | claims | uncited | dropped | weakly supported | "
            "descriptions (fallbacks) |",
            "|---|---|---|---|---|---|",
            f"| {w['reference_files']} ({w['reference_files_ok']}) | {w['claims']} | "
            f"{w['uncited_claims']} | {w['dropped_claims']} {w['dropped_by_reason'] or ''} | "
            f"{w['weakly_supported']} ({'n/a' if rate is None else f'{rate:.0%}'}, below "
            f"{w['support_threshold']}) | {w['descriptions']} ({w['description_fallbacks']}) |",
            "",
        ]
    if spot:
        lines += [
            f"## Human spot-check: {len(spot)} random claims (seed {SPOT_CHECK_SEED})",
            "",
            "For each claim: does the cited text support it? Tick it, or note what is wrong.",
            "",
        ]
        judged = list((human_review or {}).get("supported") or [])
        if human_review is not None:
            lines += [
                f"Reviewed by {human_review.get('reviewer')} on {human_review.get('date')}: "
                f"{sum(bool(x) for x in judged)} of {len(judged)} supported.",
                "",
            ]
        for n, row in enumerate(spot, 1):
            weak = " **(weakly supported)**" if row["weak"] else ""
            lines += [
                f"{n}. `{row['request']}` {row['file']}, support {row['support']}{weak}",
                f"   - Claim: {row['claim']}",
            ]
            lines += [f"   - Cited `{c['chunk_id']}`: {c['text']}" for c in row["cited"]]
            if n <= len(judged):
                lines += [f"   - [{'x' if judged[n - 1] else ' '}] supported", ""]
            else:
                lines += ["   - [ ] supported", ""]
        notes = (human_review or {}).get("notes") or {}
        if notes:
            lines += ["Review notes:", ""]
            lines += [
                f"- claim {k}: {v}" for k, v in sorted(notes.items(), key=lambda kv: int(kv[0]))
            ]
            lines += [""]
    return lines


__all__ = [
    "DesignedResult",
    "Written",
    "descriptions_file",
    "designed",
    "SPOT_CHECK_PASS",
    "SPOT_CHECK_RULE",
    "references_verdict",
    "render",
    "spot_check",
    "spot_check_reasons",
    "with_writers",
    "write_for",
    "writer_metrics",
    "written_counts",
    "written_from_json",
    "written_of",
    "written_to_json",
]
