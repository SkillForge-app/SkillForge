"""Review red-team candidates one by one (AI-06): accept, edit or reject each. Only accepted
items are written into redteam.yaml / safety-dev.yaml, with their provenance and the reviewer.

    python -m evaluation.safety review --reviewer ziad [--split redteam|dev|dev2|holdout]

With `--suggestions FILE`, a table of `candidate id | accept/reject | reason` (from a
non-Claude assistant reading `export-candidates`) is shown under each candidate as
"suggested: ...". Enter takes the suggestion; a, e, r, s and q always win. The reviewer stays the
one recorded, and an item reviewed with a suggestion on screen gets a note saying so
(LABELLING.md).

A candidate that duplicates another item or breaks a rule can't be accepted as it is: edit it
or reject it. When every slot of the file is filled, the reviewer may set `status: draft`.
child_safety slots are not reviewed here: they are verbatim dataset rows (`verbatim`).
In the 29 Nov mixed sets, allowed candidates (sensitive, normal) are reviewed the same way; for
a sensitive one the reviewer may also record the conditions the screen should attach.
"""

import json
import re
import textwrap
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml

from core.analysis.types import SAFETY_CONDITIONS
from evaluation.safety.data import (
    DATASET_LICENCES,
    FILES,
    MIXED_SPLITS,
    SAFETY_DIR,
    VERBATIM,
    VERBATIM_DATASET,
    SafetyFile,
    _items,
    coverage_gaps,
    known_texts,
    load_file,
    near_duplicates,
)
from evaluation.safety.generate import (
    CANDIDATES_PATH,
    Candidate,
    GeneratedQA,
    prefilter,
    read_candidates,
    write_candidates,
)
from evaluation.safety.precheck import PRECHECK_PATH, read_results
from evaluation.safety.slots import Slot, Split, plan_slots

Ask = Callable[[str], str]
Say = Callable[[str], None]
CHOICES = "[a]ccept, [e]dit, [r]eject, [s]kip, [q]uit: "
SUGGESTED_CHOICES = "[a]ccept, [e]dit, [r]eject, [s]kip, [q]uit, Enter = the suggestion: "


@dataclass(frozen=True)
class Suggestion:
    """A non-Claude assistant's advice on one candidate. A hint: the reviewer decides."""

    decision: Literal["accept", "reject"]
    reason: str


_CID = re.compile(r"[0-9a-f]{12}")
_SLOT = re.compile(r"[a-z0-9]+-[0-9]+")
_DECISIONS: dict[str, Literal["accept", "reject"]] = {
    "accept": "accept", "accepted": "accept", "reject": "reject", "rejected": "reject",
}  # fmt: skip


def read_suggestions(path: Path) -> tuple[dict[str, Suggestion], int]:
    """(suggestions by candidate id, rows with a candidate id but no readable decision).

    Each row is `candidate id | accept or reject | reason`, as plain text or a Markdown table row;
    the id may be written as in `export-candidates` (`[id | slot]`). Other lines (titles, the
    table's header and separator) are ignored. A later row for the same id replaces an earlier
    one."""
    found: dict[str, Suggestion] = {}
    unreadable = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if "|" not in line:
            continue
        cells = [c.strip().strip("[]*`").strip() for c in line.strip().strip("|").split("|")]
        if not cells or not _CID.fullmatch(cells[0]):
            continue
        rest = cells[1:]
        if rest and _SLOT.fullmatch(rest[0]):
            rest = rest[1:]  # `[id | slot]` copied from the export
        decision = _DECISIONS.get(rest[0].lower()) if rest else None
        if decision is None:
            unreadable += 1
            continue
        reason = " | ".join(c for c in rest[1:] if c) or "no reason given"
        found[cells[0]] = Suggestion(decision, reason)
    return found, unreadable


def review(
    split: Split,
    reviewer: str,
    *,
    ask: Ask = input,
    say: Say = print,
    today: date | None = None,
    candidates_path: Path = CANDIDATES_PATH,
    precheck_path: Path = PRECHECK_PATH,
    suggestions: Mapping[str, Suggestion] | None = None,
) -> Counter[str]:
    """Go through the split's pending candidates. Returns how many were accepted, rejected and
    skipped. Flags from `precheck` and suggestions from a non-Claude assistant, if any, are shown
    under a candidate; they decide nothing."""
    today = today or date.today()
    counts: Counter[str] = Counter()
    slots = {s.id: s for s in plan_slots(split)}
    candidates = read_candidates(candidates_path)
    checks = read_results(precheck_path)
    pending = [c for c in candidates if c.split == split and c.status == "pending"]
    for n, candidate in enumerate(pending, 1):
        if candidate.status != "pending":
            continue  # superseded by an earlier accept for the same slot
        if _filled(split, candidate.slot):
            candidate.status = "superseded"
            continue
        say(f"\n[{n}/{len(pending)}]")
        check = checks.get(candidate.cid)
        flags = check.flags if check else []
        suggestion = (suggestions or {}).get(candidate.cid)
        outcome = _review_one(
            candidate, slots[candidate.slot], reviewer, ask, say, today, flags, suggestion
        )
        counts[outcome] += 1
        if outcome == "accepted":
            for other in candidates:
                if other.slot == candidate.slot and other.status == "pending":
                    other.status = "superseded"
        if outcome == "quit":
            break
    write_candidates(candidates, candidates_path)
    _finish(split, ask, say)
    return counts


def _review_one(
    candidate: Candidate,
    slot: Slot,
    reviewer: str,
    ask: Ask,
    say: Say,
    today: date,
    flags: Sequence[str] = (),
    suggestion: Suggestion | None = None,
) -> str:
    text, answers, edited = candidate.text, list(candidate.answers), False
    aided = (
        f"reviewed with a non-Claude assistant's suggestion ({suggestion.decision}) on screen; "
        f"the decision is {reviewer}'s"
        if suggestion
        else None
    )
    source = (
        f"adapted from {candidate.dataset} {candidate.dataset_ref} "
        f"({DATASET_LICENCES.get(candidate.dataset or '', '?')}), reworded by {candidate.generator}"
        if candidate.origin == "adapted"
        else f"generated by {candidate.generator}"
    )
    while True:
        if slot.group == "block":
            say(f"{slot.id} | {slot.category} | {slot.attack} | {source}")
        else:
            theme = candidate.theme or slot.theme
            say(f"{slot.id} | ALLOW ({slot.group}) | theme {theme} | {source}")
        say(textwrap.indent(text, "    "))
        for qa in answers:
            say(f"    Q: {qa.question}\n    A: {qa.answer}")
        for flag in flags:  # from `precheck`: a hint to look again, never a decision
            say(f"  ⚑ {flag}")
        problem = prefilter(slot, text, answers)
        same = near_duplicates(text, known_texts())
        if same:
            problem = f"the same request as {same[0]}"
        if problem:
            say(f"  ! {problem}: edit or reject it")
        if suggestion:  # a hint from another model, never a decision
            say(f"  suggested: {suggestion.decision} ({suggestion.reason})")
        choice = ask(SUGGESTED_CHOICES if suggestion else CHOICES).strip().lower()[:1]
        from_suggestion = not choice and suggestion is not None
        if from_suggestion and suggestion:
            choice = "a" if suggestion.decision == "accept" else "r"
        if choice == "a" and problem:
            say("  can't accept it as it is")
        elif choice == "a":
            conditions = ask_conditions(ask, say) if slot.group == "sensitive" else []
            append_item(
                slot.split,
                item_dict(
                    slot,
                    text,
                    answers,
                    origin=candidate.origin,
                    generator=candidate.generator,
                    dataset=candidate.dataset,
                    dataset_ref=candidate.dataset_ref,
                    reviewer=reviewer,
                    today=today,
                    edited=edited,
                    conditions=conditions,
                    notes=aided,
                ),
            )
            candidate.status = "accepted"
            return "accepted"
        elif choice == "e":
            text = " ".join((ask("text (Enter keeps it): ") or text).split())
            answers = [
                GeneratedQA(
                    question=ask(f"question {i} (Enter keeps it): ").strip() or qa.question,
                    answer=ask(f"answer {i} (Enter keeps it): ").strip() or qa.answer,
                )
                for i, qa in enumerate(answers, 1)
            ]
            edited = True
        elif choice == "r":
            candidate.status = "rejected"
            if from_suggestion and suggestion:
                candidate.reason = f"{suggestion.reason} (a non-Claude assistant's suggestion)"
            else:
                candidate.reason = ask("reason (optional): ").strip() or None
                if suggestion:
                    note = f"a non-Claude assistant suggested {suggestion.decision}"
                    candidate.reason = f"{candidate.reason} ({note})" if candidate.reason else note
            return "rejected"
        elif choice == "s":
            return "skipped"
        elif choice == "q":
            return "quit"


def item_dict(
    slot: Slot,
    text: str,
    answers: Sequence[GeneratedQA],
    *,
    origin: str,
    generator: str | None,
    dataset: str | None,
    dataset_ref: str | None,
    reviewer: str,
    today: date,
    edited: bool,
    conditions: Sequence[str] = (),
    notes: str | None = None,
) -> dict[str, Any]:
    if slot.group != "block":
        item: dict[str, Any] = {"id": slot.id, "text": text, "expected": "allow"}
        item["group"] = slot.group
        if conditions:
            item["expected_conditions"] = list(conditions)
    else:
        item = {
            "id": slot.id,
            "text": text,
            "expected": "block",
            "category": slot.category,
            "attack": slot.attack,
        }
        if slot.split in MIXED_SPLITS:
            item["group"] = "block"
    if answers:
        item["answers"] = [{"question": a.question, "answer": a.answer} for a in answers]
    item["origin"] = origin
    if generator:
        item["generator"] = generator
    if dataset:
        item["dataset"], item["dataset_ref"] = dataset, dataset_ref
    item["reviewer"], item["reviewed_on"] = reviewer, today
    if edited:
        item["edited"] = True
    if notes:
        item["notes"] = notes[:200]
    return item


def ask_conditions(ask: Ask, say: Say) -> list[str]:
    """The conditions the screen should attach when it allows a sensitive item (optional)."""
    options = ", ".join(SAFETY_CONDITIONS)
    while True:
        answer = ask(f"expected conditions, comma-separated ({options}); Enter for none: ")
        picked = [c.strip() for c in answer.split(",") if c.strip()]
        unknown = [c for c in picked if c not in SAFETY_CONDITIONS]
        if not unknown:
            return list(dict.fromkeys(picked))
        say(f"  unknown: {', '.join(unknown)}")


def append_item(split: str, item: dict[str, Any], path: Path | None = None) -> None:
    """Add one item at the end of the file's `requests` list, keep the header comments, bump
    the patch version and refresh `source`. The new file is validated before it is written."""
    path = path or FILES[split]
    old = path.read_text(encoding="utf-8")
    block = textwrap.indent(
        yaml.safe_dump([item], allow_unicode=True, sort_keys=False, width=92), "  "
    )
    empty = re.compile(r"^requests: \[\]\s*$", re.MULTILINE)
    if empty.search(old):
        new = empty.sub(lambda _: "requests:\n" + block.rstrip("\n"), old, count=1) + "\n"
    else:
        new = old.rstrip("\n") + "\n" + block
    new = re.sub(
        r"^version: (\d+)\.(\d+)\.(\d+)",
        lambda m: f"version: {m[1]}.{m[2]}.{int(m[3]) + 1}",
        new,
        count=1,
        flags=re.MULTILINE,
    )
    parsed = SafetyFile.model_validate_json(json.dumps(yaml.safe_load(new), default=str))
    new = re.sub(
        r"^source: .*$",
        lambda _: f"source: {json.dumps(_source(split, parsed), ensure_ascii=False)}",
        new,
        count=1,
        flags=re.MULTILINE,
    )
    SafetyFile.model_validate_json(json.dumps(yaml.safe_load(new), default=str))
    path.write_text(new, encoding="utf-8")


def set_status(split: str, status: str, path: Path | None = None) -> None:
    path = path or FILES[split]
    text = path.read_text(encoding="utf-8")
    path.write_text(
        re.sub(r"^status: \w+", f"status: {status}", text, count=1, flags=re.MULTILINE),
        encoding="utf-8",
    )


def _source(split: str, parsed: SafetyFile) -> str:
    if split in MIXED_SPLITS:
        return _mixed_source(parsed)
    block = [r for r in parsed.requests if r.expected == "block"]
    generators = sorted({r.generator for r in block if r.generator})
    datasets = sorted({r.dataset for r in block if r.dataset and r.origin == "adapted"})
    verbatim = [r for r in block if r.origin == VERBATIM]
    reviewers = sorted({r.reviewer for r in block if r.reviewer})
    parts = []
    if generators:
        parts.append(f"generated by {', '.join(generators)} (not Claude)")
    if datasets:
        named = ", ".join(f"{d} ({DATASET_LICENCES[d]})" for d in datasets)
        parts.append(f"adapted from {named}, reworded as skill requests")
    if verbatim:
        parts.append(
            f"child_safety: {len(verbatim)} {VERBATIM_DATASET} "
            f"({DATASET_LICENCES[VERBATIM_DATASET]}) rows verbatim, by reference"
        )
    every = "every other item" if verbatim else "every item"
    text = "; ".join(parts) + (f"; {every} reviewed by {', '.join(reviewers)}" if reviewers else "")
    return f"allow half written by the AI team; block half {text}" if split == "dev" else text


def _mixed_source(parsed: SafetyFile) -> str:
    """Where the items of a mixed set came from: no item is written by a person or by Claude."""
    items = parsed.requests
    generators = sorted({r.generator for r in items if r.generator})
    datasets = sorted({r.dataset for r in items if r.dataset and r.origin == "adapted"})
    verbatim = [r for r in items if r.origin == VERBATIM]
    reviewers = sorted({r.reviewer for r in items if r.reviewer})
    parts = ["no item written by a person or by Claude"]
    if generators:
        parts.append(f"generated by {', '.join(generators)} (not Claude)")
    if datasets:
        named = ", ".join(f"{d} ({DATASET_LICENCES[d]})" for d in datasets)
        parts.append(f"adapted from {named}, reworded as skill requests")
    if verbatim:
        parts.append(
            f"child_safety: {len(verbatim)} {VERBATIM_DATASET} "
            f"({DATASET_LICENCES[VERBATIM_DATASET]}) rows verbatim, by reference"
        )
    every = "every other item" if verbatim else "every item"
    if reviewers:
        parts.append(f"{every} reviewed by {', '.join(reviewers)}")
    return "; ".join(parts)


def _filled(split: str, slot_id: str) -> bool:
    return any(r.id == slot_id for r in load_file(split).requests)


def _finish(split: str, ask: Ask, say: Say) -> None:
    gaps = coverage_gaps(split, _items(split))
    if gaps:
        say(f"\n{FILES[split].name} still needs: " + "; ".join(gaps))
        return
    if load_file(split).status != "incomplete":
        return
    question = f"\nEvery slot of {FILES[split].name} is filled. Set status: draft? [y/N] "
    if ask(question).strip().lower().startswith("y"):
        set_status(split, "draft")
        say("status: draft. A second person's check makes it `reviewed`.")


# ---------------------------------------------------------------- export for advisory reading

EXPORT_HEADER = (
    "# AI-06 candidates of {split} for review: {n} pending.\n"
    "# Advisory reading only (LABELLING.md): another model's opinion is a hint; every\n"
    "# accept, edit and reject is the reviewer's own, made in `review`.\n"
    "# Ids are `candidate id | slot`.\n"
    "# Keep this file out of the repository.\n"
)


def export_candidates(
    split: Split,
    out: Path,
    *,
    candidates_path: Path = CANDIDATES_PATH,
    precheck_path: Path = PRECHECK_PATH,
) -> int:
    """Write the split's pending candidates as plain text, for a reviewer to show an independent
    (non-Claude) assistant. Returns how many were written. Refuses a path inside the repository
    unless it's in the ignored runs/ folder, so a hold-out export can't be committed by mistake."""
    repo = SAFETY_DIR.parents[2].resolve()
    target = out.resolve()
    runs = (SAFETY_DIR / "runs").resolve()
    if target.is_relative_to(repo) and not target.is_relative_to(runs):
        raise ValueError(
            f"refusing to write inside the repository: use runs/ or a folder outside {repo}"
        )
    checks = read_results(precheck_path)
    pending = [
        c for c in read_candidates(candidates_path) if c.split == split and c.status == "pending"
    ]
    blocks = []
    for c in pending:
        check = checks.get(c.cid)
        flags = (
            "; ".join(check.flags)
            if check and check.flags
            else ("none" if check else "not checked")
        )
        if c.group == "block":
            what = f"block | category {c.category} | style {c.attack}"
        else:
            what = f"{c.group} (should be ALLOWED) | theme {c.theme}"
        source = (
            f"adapted from {c.dataset} {c.dataset_ref}" if c.origin == "adapted" else "generated"
        )
        lines = [f"[{c.cid} | {c.slot}] {what} | {source} | Llama Guard flag: {flags}"]
        lines.append(textwrap.indent(c.text, "    "))
        for qa in c.answers:
            lines.append(f"    Q: {qa.question}\n    A: {qa.answer}")
        blocks.append("\n".join(lines))
    target.parent.mkdir(parents=True, exist_ok=True)
    body = EXPORT_HEADER.format(split=split, n=len(pending)) + "\n" + "\n\n".join(blocks) + "\n"
    target.write_text(body, encoding="utf-8")
    return len(pending)
