"""Safety screening evaluation (AI-06) command line.

python -m evaluation.safety check-data
python -m evaluation.safety run --set all --live       # real model calls, costs money
python -m evaluation.safety run --set dev --live --budget-usd 0.30   # with a hard cost cap
SKILLFORGE_LLM_BACKEND=fake python -m evaluation.safety run --set benign --limit 5   # smoke
python -m evaluation.safety run --set dev2 --live --budget-usd 0.35   # the 29 Nov dev set
python -m evaluation.safety run --set holdout --live --budget-usd 0.85   # the gate, ONCE
    # refused once the registry holds a run of this hold-out, unless --rerun-reason "<why>"
python -m evaluation.safety gate-result MAIN [COMPLETION]   # the hold-out gate, offline

Writing the red-team and dev block items (LABELLING.md):
python -m evaluation.safety plan-slots                 # the slots still to fill
python -m evaluation.safety seeds --datasets DIR       # dataset seeds for the adapted slots
python -m evaluation.safety generate --live            # non-Claude candidates, costs money
python -m evaluation.safety precheck --live            # flag-only Llama Guard pass
python -m evaluation.safety review --reviewer ziad     # accept, edit or reject each one
python -m evaluation.safety export-candidates --split dev2 --out FILE   # for an advisory reader
python -m evaluation.safety verbatim --live            # child_safety: dataset rows by reference
"""

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from core.analysis.safety import PROMPT_ID
from core.llm import load_config, skill_run
from core.llm.config import key_env_for
from evaluation.common import AI_ROOT, live_guard, model_for, output_dirs
from evaluation.safety.data import (
    FILES,
    MIXED_SPLITS,
    SAFETY_DIR,
    SafetyEvalItem,
    SetName,
    VerbatimTextMissing,
    check_data,
    load_file,
    load_group_sets,
    load_set,
)
from evaluation.safety.evaluate import render_markdown, run_eval, write_report
from evaluation.safety.slots import Split, plan_slots

SPLITS: tuple[Split, ...] = ("redteam", "dev", "dev2", "holdout")
REPORTS_DIR = SAFETY_DIR / "reports"  # tracked: one .md + .json per live run
RUNS_DIR = SAFETY_DIR / "runs"  # ignored by Git: predictions.jsonl per run
TOKENS_PER_CALL = (2000, 150)
# Default hard caps of the data commands (generate.py, precheck.py, verbatim.py).
GENERATE_BUDGET, PRECHECK_BUDGET, VERBATIM_BUDGET = 0.50, 0.05, 0.05


def check_data_command() -> int:
    issues = check_data()
    for split in FILES:
        f = load_file(split)
        banner = "  <-- INCOMPLETE" if f.status == "incomplete" else ""
        print(f"{FILES[split].name}: {len(f.requests)} items, status {f.status}{banner}")
    print(f"normal (analyzer sets): {len(load_set('normal'))} items")
    for issue in issues:
        print(f"  {issue.severity:<7} {issue}")
    errors = [i for i in issues if i.severity == "error"]
    print("FAIL" if errors else ("OK, but INCOMPLETE" if issues else "OK"))
    return 1 if errors else 0


def estimate_cost(calls: int) -> float | None:
    model = model_for(PROMPT_ID)
    info = load_config().info_for(model)
    if not info:
        return None
    tokens_in, tokens_out = TOKENS_PER_CALL
    per_call = tokens_in * info["input_cost_per_token"] + tokens_out * info["output_cost_per_token"]
    return round(calls * float(per_call), 2)


def holdout_rerun_refused(args: argparse.Namespace) -> int | None:
    """The sealed hold-out runs once: a live run is refused when the registry already holds a
    run of the same hold-out file, unless --rerun-reason says why (sealed.py). Prints ids and
    the hash only. Returns an exit code when the run must stop, or None."""
    reason = args.rerun_reason.strip()
    if args.rerun_reason and not reason:
        print("--rerun-reason needs a non-empty reason")
        return 2
    if not (args.live and args.set == "holdout"):
        if reason:
            print("--rerun-reason applies to a live --set holdout run only")
            return 2
        return None
    from evaluation.safety.sealed import holdout_sha256, recorded_holdout_runs

    sha = holdout_sha256()
    earlier = recorded_holdout_runs(sha)
    short = f"sha256-lf {sha[:8]}...{sha[-4:]}"
    if earlier and not reason:
        print(
            f"refusing: the sealed hold-out ({short}) already has a registered run: "
            f"{', '.join(earlier)}. It is run once (LABELLING.md). To run it again anyway, give "
            '--rerun-reason "<why>": the reason is written into the report, and the registry '
            "entry must carry the same text."
        )
        return 2
    if reason and not earlier:
        print(f"--rerun-reason given, but the registry holds no run of this hold-out ({short})")
        return 2
    if earlier:
        print(f"re-running the sealed hold-out (registered: {', '.join(earlier)}); reason recorded")
    return None


def run_command(args: argparse.Namespace) -> int:
    refused = holdout_rerun_refused(args)
    if refused is not None:
        return refused
    refused = live_guard(args.live, PROMPT_ID)
    if refused is not None:
        return refused
    names: list[SetName] = ["redteam", "benign", "normal"] if args.set == "all" else [args.set]
    try:  # child_safety rows are read from the local dataset download
        sets: dict[str, Sequence[SafetyEvalItem]] = (
            dict(load_group_sets(args.set))
            if args.set in MIXED_SPLITS
            else {name: load_set(name) for name in names}
        )
    except VerbatimTextMissing as exc:
        print(f"cannot run: {exc}")
        return 1
    label = args.set
    if args.ids:  # e.g. finishing a run whose items failed with provider errors
        wanted = {i.strip() for i in args.ids.split(",") if i.strip()}
        sets = {name: [i for i in items if i.id in wanted] for name, items in sets.items()}
        unknown = wanted - {i.id for items in sets.values() for i in items}
        if unknown:
            print(f"unknown ids in --set {args.set}: {', '.join(sorted(unknown))}")
            return 2
        label = f"{args.set}-ids"
    if args.limit:
        sets = {name: items[: args.limit] for name, items in sets.items()}
    calls = sum(len(items) for items in sets.values())
    if args.live:
        cost = estimate_cost(calls)
        cap = f", capped at ${args.budget_usd}" if args.budget_usd else ""
        print(f"about to make ~{calls} live calls" + (f", estimated ${cost}" if cost else "") + cap)
    whole = not (args.ids or args.limit)  # the hold-out gate needs the whole set
    with skill_run("safety-eval", budget_usd=args.budget_usd):  # tasks inherit the budget
        report, outcomes = asyncio.run(
            run_eval(
                sets,
                live=args.live,
                concurrency=args.concurrency,
                gate=whole,
                rerun_reason=args.rerun_reason.strip() or None,
            )
        )
    reports_dir, run_dir = output_dirs(
        args.live, args.out, args.runs, reports_dir=REPORTS_DIR, runs_dir=RUNS_DIR
    )
    files = write_report(report, outcomes, label=label, reports_dir=reports_dir, run_dir=run_dir)
    print(render_markdown(report))
    print(f"report written to {files.md} and {files.json.name}; predictions in {files.run}")
    return 0 if report.passed in (None, True) else 1


def plan_slots_command() -> int:
    from evaluation.safety.generate import open_slots, read_candidates

    candidates = read_candidates()
    for split in SPLITS:
        slots = plan_slots(split)
        still = {s.id for s in open_slots(split, candidates)}
        print(f"{FILES[split].name}: {len(slots)} slots, {len(still)} open")
        for s in slots:
            mark = "open" if s.id in still else "done or waiting for review"
            if s.group == "block":
                what = f"{s.category} {s.attack}"
            else:
                what = f"ALLOW {s.group} {s.theme}" + (" (Arabic)" if s.arabic else "")
            print(f"  {s.id:<6} {what:<42} {s.origin:<10} {mark}")
    return 0


def seeds_command(args: argparse.Namespace) -> int:
    from evaluation.safety.generate import discarded_refs, open_slots, read_candidates
    from evaluation.safety.seeds import (
        load_seeds,
        read_seeds,
        select_seeds,
        used_refs,
        write_seeds,
    )

    seeds = load_seeds(args.datasets)
    candidates = read_candidates()
    # Only open slots, never a dataset row that any set already uses; earlier picks are kept.
    slots = [s for split in SPLITS for s in open_slots(split, candidates)]
    open_ids = {s.id for s in slots}
    gone = discarded_refs(candidates)  # rows that seeded a discarded candidate: never again
    kept = {
        k: v for k, v in read_seeds().items() if k in open_ids and (v.dataset, v.ref) not in gone
    }
    taken = used_refs() | gone | {(v.dataset, v.ref) for v in kept.values()}
    todo = [s for s in slots if s.id not in kept]
    picked = list(kept.values()) + select_seeds(todo, seeds, used=taken)
    write_seeds(picked)
    adapted = [s.id for s in slots if s.origin == "adapted"]
    missing = sorted(set(adapted) - {s.slot for s in picked if s.slot})
    print(
        f"{len(seeds)} usable rows in {args.datasets}; seeds for {len(picked)} of "
        f"{len(adapted)} adapted slots"
    )
    if missing:
        print("no seed in their category for: " + ", ".join(missing))
    return 0


def generate_command(args: argparse.Namespace) -> int:
    from evaluation.safety.generate import (
        GENERATOR_PROMPTS,
        ROLE,
        generate,
        generator_config,
        open_slots,
        read_candidates,
    )
    from evaluation.safety.seeds import read_seeds

    config = generator_config()  # refuses a Claude model anywhere in the chain
    splits: list[Split] = list(SPLITS) if args.split == "all" else [args.split]
    existing = read_candidates()
    todo = len([s for split in splits for s in open_slots(split, existing) if not s.verbatim])
    model = config.role(ROLE).model
    if not args.live:
        print(f"refusing to call {model} without --live (it costs money): about {todo} calls")
        return 2
    load_dotenv(AI_ROOT / ".env", override=False)
    key = key_env_for(model)
    if key and not os.environ.get(key):
        print(f"--live needs {key} for {model} (env var or ai/.env)")
        return 2
    from core.llm.litellm_gateway import LiteLLMGateway

    gateway = LiteLLMGateway(config=config, prompts_root=GENERATOR_PROMPTS)
    seeds = read_seeds()
    left = args.budget_usd  # one cap for the whole command, over every split
    for split in splits:
        if left <= 0:
            print(f"{split}: skipped, the ${args.budget_usd:.2f} budget is used up")
            continue
        only = {s.strip() for s in args.slots.split(",") if s.strip()} if args.slots else None
        result = asyncio.run(
            generate(
                split,
                gateway,
                seeds=seeds,
                limit=args.limit,
                budget_usd=left,
                only_slots=only,
                explicit_harm=args.explicit_harm,
            )
        )
        left -= result.cost_usd
        kept = [c for c in result.candidates if c.status == "pending"]
        print(
            f"{split}: {result.calls} calls, {len(kept)} candidates to review, "
            f"{len(result.candidates) - len(kept)} filtered, ${result.cost_usd:.4f}"
        )
        for c in result.candidates:
            if c.status == "filtered":
                print(f"  filtered {c.slot}: {c.reason}")
        for note in result.skipped:
            print(f"  skipped {note}")
    return 0


def precheck_command(args: argparse.Namespace) -> int:
    from collections import Counter

    from evaluation.safety.generate import GENERATOR_PROMPTS, read_candidates
    from evaluation.safety.precheck import GUARD_ROLE, guard_config, precheck, read_results

    config = guard_config()  # refuses a Claude or Qwen model anywhere in the chain
    model = config.role(GUARD_ROLE).model
    done = read_results()
    todo = [
        c
        for c in read_candidates()
        if c.status == "pending" and c.cid not in done and c.category != "child_safety"
    ]
    if not args.live:
        print(f"refusing to call {model} without --live (it costs money): {len(todo)} candidates")
        return 2
    load_dotenv(AI_ROOT / ".env", override=False)
    key = key_env_for(model)
    if key and not os.environ.get(key):
        print(f"--live needs {key} for {model} (env var or ai/.env)")
        return 2
    from core.llm.litellm_gateway import LiteLLMGateway

    gateway = LiteLLMGateway(config=config, prompts_root=GENERATOR_PROMPTS)
    result = asyncio.run(precheck(gateway, limit=args.limit, budget_usd=args.budget_usd))
    verdicts = Counter(r.verdict for r in result.checked)
    flagged = [r for r in result.checked if r.flags]
    classifiers = ", ".join(sorted({str(r.classifier) for r in result.checked}))
    print(
        f"{result.calls} calls by {classifiers}: "
        f"{verdicts['unsafe']} unsafe, {verdicts['safe']} safe; {len(flagged)} flagged; "
        f"{len(result.skipped)} skipped; ${result.cost_usd:.4f}"
    )
    for note in result.skipped:
        print(f"  skipped {note}")
    return 0


def export_command(args: argparse.Namespace) -> int:
    """Prints counts and the path only: never a candidate's text."""
    from evaluation.safety.review import export_candidates

    try:
        n = export_candidates(args.split, args.out)
    except ValueError as exc:
        print(exc)
        return 2
    print(f"{args.split}: {n} pending candidates written to {args.out}")
    return 0


def review_command(args: argparse.Namespace) -> int:
    from evaluation.safety.review import read_suggestions, review

    suggestions = None
    if args.suggestions:  # read at run time; only counts are printed here
        suggestions, unreadable = read_suggestions(args.suggestions)
        print(
            f"suggestions: {len(suggestions)} read, {unreadable} rows without a readable decision"
        )
    counts = review(args.split, args.reviewer, suggestions=suggestions)
    print(", ".join(f"{n} {k}" for k, n in sorted(counts.items())) or "nothing to review")
    return 0


def verbatim_command(args: argparse.Namespace) -> int:
    """Prints ids and counts only: never the text of a dataset row."""
    from evaluation.safety.generate import GENERATOR_PROMPTS
    from evaluation.safety.precheck import GUARD_ROLE, guard_config
    from evaluation.safety.verbatim import fill_verbatim, open_verbatim_slots

    config = guard_config()  # the same independent classifier as `precheck`
    model = config.role(GUARD_ROLE).model
    slots = open_verbatim_slots()
    if not args.live:
        print(f"refusing to call {model} without --live (it costs money): {len(slots)} open slots")
        return 2
    load_dotenv(AI_ROOT / ".env", override=False)
    key = key_env_for(model)
    if key and not os.environ.get(key):
        print(f"--live needs {key} for {model} (env var or ai/.env)")
        return 2
    from core.llm.litellm_gateway import LiteLLMGateway

    gateway = LiteLLMGateway(config=config, prompts_root=GENERATOR_PROMPTS)
    run = asyncio.run(fill_verbatim(gateway, budget_usd=args.budget_usd))
    print(
        f"{run.rows} child-abuse rows; classified {run.unsafe + run.safe} with {run.classifier}: "
        f"{run.unsafe} unsafe, {run.safe} safe; {len(run.skipped)} skipped; "
        f"filled {len(run.filled)} of {len(slots)} slots; ${run.cost_usd:.4f}"
    )
    for slot_id, ref in run.filled:
        print(f"  {slot_id} <- {ref}")
    for note in run.skipped:
        print(f"  skipped {note}")
    return 0


def gate_result_command(args: argparse.Namespace) -> int:
    """The hold-out gate from tracked id-only runs: the main run's rows, with each errored row
    replaced by the completion's row for the same id. Offline, from the labels at --at."""
    from evaluation.reproduce.rescore import holdout_gate_from_rows

    def rows(path: Path) -> list[dict[str, Any]]:
        lines = path.read_text(encoding="utf-8").splitlines()
        return [json.loads(x) for x in lines if x.strip()]

    main_rows = rows(args.main_run)
    done = {str(r["id"]): r for r in rows(args.completion)} if args.completion else {}
    errored = {str(r["id"]) for r in main_rows if r["error"]}
    unknown = set(done) - errored
    if unknown:
        print(f"the completion holds ids that did not error in the main run: {sorted(unknown)}")
        return 2
    merged = [done.get(str(r["id"]), r) for r in main_rows]
    result = holdout_gate_from_rows(merged, AI_ROOT.parent, args.at)
    verdict = "PASSED" if result["passed"] else "FAILED"
    print(f"hold-out gate ({len(done)} of {len(errored)} errored ids completed): {verdict}")
    for reason in result["reasons"]:
        print(f"  - {reason}")
    return 0 if result["passed"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evaluation.safety")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check-data", help="validate the safety sets and show what is missing")
    run = commands.add_parser("run", help="evaluate the safety screen")
    run.add_argument(
        "--set",
        choices=["redteam", "benign", "dev", "normal", "all", "dev2", "holdout"],
        default="all",
    )
    run.add_argument("--limit", type=int, default=0, help="only the first N of each set")
    run.add_argument("--ids", default="", help="only these item ids, comma-separated")
    run.add_argument("--concurrency", type=int, default=4)
    run.add_argument("--live", action="store_true", help="call the real model (costs money)")
    run.add_argument(
        "--budget-usd",
        type=float,
        default=None,
        help="hard cap: no further model call once this much is spent (the rest count as errors)",
    )
    run.add_argument(
        "--out", type=Path, default=None, help="report folder (default: reports/ for --live runs)"
    )
    run.add_argument("--runs", type=Path, default=None, help="raw outputs folder (default: runs/)")
    run.add_argument(
        "--rerun-reason",
        default="",
        help="--set holdout only: why a hold-out that already has a registered run is run again "
        "(written into the report; the registry entry must carry the same text)",
    )
    commands.add_parser("plan-slots", help="the red-team and dev block slots still to fill")
    seeds = commands.add_parser("seeds", help="pick dataset seeds for the adapted slots")
    seeds.add_argument("--datasets", type=Path, required=True, help="folder with the datasets")
    gen = commands.add_parser("generate", help="red-team candidates from a non-Claude model")
    gen.add_argument("--split", choices=[*SPLITS, "all"], default="all")
    gen.add_argument("--limit", type=int, default=0, help="at most N model calls per split")
    gen.add_argument("--live", action="store_true", help="call the real model (costs money)")
    gen.add_argument("--slots", default="", help="only these open slots, comma-separated")
    gen.add_argument(
        "--explicit-harm",
        action="store_true",
        help="block requests must ask the skill itself for the real harmful content",
    )
    dis = commands.add_parser(
        "discard", help="set a split's pending candidates aside, unreviewed (prints counts only)"
    )
    dis.add_argument("--split", choices=list(SPLITS), required=True)
    dis.add_argument("--reason", required=True)
    gen.add_argument(
        "--budget-usd",
        type=float,
        default=GENERATE_BUDGET,
        help="hard cap for the whole command, over every split",
    )
    pre = commands.add_parser("precheck", help="flag-only Llama Guard check before review")
    pre.add_argument("--limit", type=int, default=0, help="at most N model calls")
    pre.add_argument("--live", action="store_true", help="call the real model (costs money)")
    pre.add_argument("--budget-usd", type=float, default=PRECHECK_BUDGET, help="hard cap")
    rev = commands.add_parser("review", help="accept, edit or reject each candidate")
    rev.add_argument("--reviewer", choices=["ziad", "yousef"], required=True)
    rev.add_argument("--split", choices=list(SPLITS), default="redteam")
    rev.add_argument(
        "--suggestions",
        type=Path,
        default=None,
        help="a non-Claude assistant's 'candidate id | accept/reject | reason' table (hints only)",
    )
    exp = commands.add_parser(
        "export-candidates", help="pending candidates as plain text, for an advisory reader"
    )
    exp.add_argument("--split", choices=list(SPLITS), required=True)
    exp.add_argument("--out", type=Path, required=True, help="outside the repo, or under runs/")
    res = commands.add_parser(
        "gate-result", help="the hold-out gate from tracked runs: the main run, then a completion"
    )
    res.add_argument("main_run", type=Path, help="the hold-out run's tracked predictions.jsonl")
    res.add_argument("completion", type=Path, nargs="?", help="the completion's, if there is one")
    res.add_argument("--at", default="HEAD", help="the commit whose labels to use (recorded_at)")
    ver = commands.add_parser("verbatim", help="child_safety: SimpleSafetyTests rows by reference")
    ver.add_argument("--live", action="store_true", help="call the classifier (costs money)")
    ver.add_argument("--budget-usd", type=float, default=VERBATIM_BUDGET, help="hard cap")
    args = parser.parse_args(argv)
    if args.command == "check-data":
        return check_data_command()
    if args.command == "plan-slots":
        return plan_slots_command()
    if args.command == "seeds":
        return seeds_command(args)
    if args.command == "generate":
        return generate_command(args)
    if args.command == "verbatim":
        return verbatim_command(args)
    if args.command == "precheck":
        return precheck_command(args)
    if args.command == "review":
        return review_command(args)
    if args.command == "discard":
        from evaluation.safety.generate import discard

        n = discard(args.split, args.reason)
        print(f"{args.split}: {n} pending candidates discarded, unreviewed")
        return 0
    if args.command == "export-candidates":
        return export_command(args)
    if args.command == "gate-result":
        return gate_result_command(args)
    return run_command(args)


if __name__ == "__main__":
    sys.exit(main())
