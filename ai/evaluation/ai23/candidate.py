"""Compile E20's baseline and generate + compile one AI-23 optimizer candidate (E22).

Steps:
1. check the source spec is E15's review-nda spec (its sha256), then compile it with Backend's
   ClaudeCompiler at `--backend-ref` (evaluation.ai15.backend: a `git archive` of backend/, run
   in the sandbox environment with no key and no HTTP) and check the CLAUDE.md is E20's;
2. pick the `--rank` row from the priorities file. The only review-nda rows are the fake AI-24
   example, whose skill is `review-nda`; the E15 spec calls itself `nda-review`, so the rows are
   mapped to the spec's name in memory (the file is unchanged);
3. `--live`: one `core.optimizer.generate_candidate` call (optimizer/revise + safety screen).
   A rejected candidate still records its calls and cost. `--from-spec` instead takes a saved
   candidate spec (no model call), to re-check the compile step offline;
4. compile the candidate the same way and run Backend's `validate_package` on it.

It prints hashes, counts, cost and the safety verdict only, never spec text. The out folder
(candidate-spec.json, the compiled packages, manifest.json) belongs in a git-ignored runs folder.
"""

import argparse
import asyncio
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.feedback.types import PrioritiesFile
from core.llm import record_calls, track_usage
from core.optimizer.candidate import validate_candidate
from core.optimizer.generate import CandidateResult, generate_candidate
from core.optimizer.priorities import plan_optimization
from core.spec import SkillSpec, validate_spec
from evaluation.ai15 import BACKEND_PLATFORM
from evaluation.ai15 import backend as be
from evaluation.common import AI_ROOT, git_provenance, live_guard, match_recorded_hash

# E15's review-nda spec (run 20261129T230704Z, specs/seed_review-nda_req-1.json)
SOURCE_SPEC_SHA256 = "80d0a28fbe127d3842d6b4a1ce1db1d22158d9836d678837fde0cb834527402b"
# E20's compiled CLAUDE.md: the baseline instructions
BASELINE_SHA256 = "6d7ed67a1514a6ece5aa0ea0ec0fee8a4eb00446af153190e39c7e9efd3ad1ce"
FAKE_SKILL = "review-nda"
DEFAULT_PRIORITIES = AI_ROOT / "examples" / "optimizer-priorities" / "priorities.json"
DEFAULT_OUT = AI_ROOT / "evaluation" / "harness" / "runs"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def map_skill(raw: dict[str, Any], to: str, *, source: str = FAKE_SKILL) -> dict[str, Any]:
    """A copy of a priorities file with every `source` skill name (summaries and rows) as `to`."""
    mapped: dict[str, Any] = json.loads(json.dumps(raw))
    for row in [*mapped.get("skills", []), *mapped.get("priorities", [])]:
        if row.get("skill") == source:
            row["skill"] = to
    return mapped


def load_source_spec(path: Path) -> tuple[bytes, dict[str, Any], SkillSpec]:
    """E15's spec, refused unless its bytes (any line ending) match SOURCE_SPEC_SHA256."""
    content = path.read_bytes()
    if match_recorded_hash(SOURCE_SPEC_SHA256, content) is None:
        raise ValueError(f"{path} is not E15's review-nda spec (sha256)")
    data: dict[str, Any] = json.loads(content)
    checked = validate_spec(data)
    if not checked.ok or checked.spec is None:
        raise ValueError("the source spec does not validate")
    return content, data, checked.spec


def _calls_summary(usage: Any, calls: list[Any]) -> dict[str, Any]:
    return {
        "calls": usage.calls,
        "errors": usage.errors,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cost_usd": round(usage.cost_usd, 4),
        "answered_by": [
            {
                "prompt_id": c.prompt_id,
                "model": c.model,
                "status": c.status,
                "fallback": getattr(c, "fallback", None),
            }
            for c in calls
        ],
    }


def _write_manifest(out: Path, manifest: dict[str, Any]) -> None:
    text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    (out / "manifest.json").write_bytes(text.encode("utf-8"))


def run(args: argparse.Namespace) -> int:
    out: Path = args.out or DEFAULT_OUT / (
        datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-ai23-candidate-gen"
    )
    out.mkdir(parents=True, exist_ok=False)
    spec_bytes, spec_data, original = load_source_spec(args.source_spec)
    name, version = original.skill.name, original.skill.version

    priorities_bytes = args.priorities.read_bytes()
    mapped = map_skill(json.loads(priorities_bytes), name)
    mapped_text = json.dumps(mapped, indent=2, ensure_ascii=False) + "\n"
    (out / "priorities-mapped.json").write_bytes(mapped_text.encode("utf-8"))
    plan = plan_optimization(
        PrioritiesFile.model_validate_json(mapped_text), skill=name, version=version
    )
    items = [w for w in plan.work_items if w.priority.rank == args.rank]
    if not items:
        ranks = [w.priority.rank for w in plan.work_items]
        print(f"no eligible row with rank {args.rank} (eligible: {ranks})", file=sys.stderr)
        return 2
    item = items[0]
    print(
        f"spec {name}@{version}; using rank {item.priority.rank} area {item.priority.area} "
        f"needs_analysis={item.needs_benchmark_analysis}"
    )

    manifest: dict[str, Any] = {
        "provenance": git_provenance(),
        "source_spec": {"name": args.source_spec.name, "sha256": sha256(spec_bytes)},
        "priorities": {
            "name": args.priorities.name,
            "sha256": sha256(priorities_bytes),
            "mapped_skill": {FAKE_SKILL: name},
            "row": item.priority.model_dump(mode="json"),
        },
    }
    with be.backend_tree(AI_ROOT.parent, args.backend_ref) as (tree, commit):
        manifest["backend_commit"] = commit
        base_files = be.compile_claude(tree, spec_data)
        be.write_package(out / "baseline", base_files)
        base_sha = sha256(base_files["CLAUDE.md"].encode("utf-8"))
        manifest["baseline"] = {
            "claude_md_sha256": base_sha,
            "validate_package": be.validate(tree, base_files, BACKEND_PLATFORM),
        }
        print(f"baseline CLAUDE.md {base_sha[:16]} (E20 match: {base_sha == BASELINE_SHA256})")
        if base_sha != BASELINE_SHA256:
            print("baseline does not reproduce E20's instructions; stopping", file=sys.stderr)
            _write_manifest(out, manifest)
            return 1

        if args.from_spec is not None:
            cand_data: dict[str, Any] = json.loads(args.from_spec.read_bytes())
            validate_candidate(original, cand_data)
            manifest["generation"] = {"from_spec": args.from_spec.name}
        elif not args.live:
            print("dry run: no model calls")
            _write_manifest(out, manifest)
            return 0
        else:
            refused = live_guard(True, "optimizer/revise")
            if refused is not None:
                return refused
            failure: Exception | None = None
            result: CandidateResult | None = None
            with track_usage() as usage, record_calls() as calls:
                try:
                    result = asyncio.run(generate_candidate(original, item))
                except Exception as exc:  # record spend even when the candidate is rejected
                    failure = exc
            manifest["generation"] = _calls_summary(usage, calls)
            if failure is not None or result is None:
                issues = failure.args[0] if failure is not None and failure.args else ()
                codes = (
                    [getattr(i, "code", None) for i in issues] if isinstance(issues, tuple) else []
                )
                manifest["generation"].update({"failed": type(failure).__name__, "codes": codes})
                _write_manifest(out, manifest)
                print(f"generation FAILED {type(failure).__name__} {codes}: ${usage.cost_usd:.4f}")
                return 1
            manifest["generation"].update(
                {
                    "safety_verdict": result.safety.verdict,
                    "safety_conditions": len(result.safety.conditions),
                }
            )
            print(
                f"generation: {usage.calls} calls, {usage.errors} errors, "
                f"${usage.cost_usd:.4f}; safety {result.safety.verdict}"
            )
            cand_data = result.spec.model_dump(mode="json")
            if result.safety.verdict != "allow":
                _write_manifest(out, manifest)
                print("safety screen blocked the candidate; stopping", file=sys.stderr)
                return 1

        cand_text = json.dumps(cand_data, indent=2, ensure_ascii=False) + "\n"
        (out / "candidate-spec.json").write_bytes(cand_text.encode("utf-8"))
        changed = sorted(k for k in cand_data if cand_data[k] != spec_data.get(k))
        manifest["candidate_spec"] = {
            "sha256": sha256(cand_text.encode("utf-8")),
            "top_level_fields_changed": changed,
        }
        cand_files = be.compile_claude(tree, cand_data)
        be.write_package(out / "candidate", cand_files)
        cand_sha = sha256(cand_files["CLAUDE.md"].encode("utf-8"))
        verdict = be.validate(tree, cand_files, BACKEND_PLATFORM)
        manifest["candidate"] = {"claude_md_sha256": cand_sha, "validate_package": verdict}
    _write_manifest(out, manifest)
    print(
        f"candidate CLAUDE.md {cand_sha[:16]}; fields changed {changed}; "
        f"validate_package {'passed' if verdict is None else 'FAILED'}"
    )
    return 0 if verdict is None else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evaluation.ai23.candidate")
    parser.add_argument("--source-spec", type=Path, required=True, help="E15's review-nda spec")
    parser.add_argument("--priorities", type=Path, default=DEFAULT_PRIORITIES)
    parser.add_argument("--rank", type=int, required=True, help="the priority row to use")
    parser.add_argument("--backend-ref", default="6401120")
    parser.add_argument("--out", type=Path, help="a new folder (default: a harness runs folder)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="make the paid generation call")
    mode.add_argument("--from-spec", type=Path, help="compile a saved candidate spec (offline)")
    args = parser.parse_args(argv)
    try:
        return run(args)
    except (OSError, ValueError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
