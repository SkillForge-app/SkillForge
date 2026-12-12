"""Run the AI-16 harness inside the evaluation sandbox in fake mode (OPS-14's done-when).

For each skill of the seed benchmark release, this runs AI's own CLI entry point,
`python -m evaluation.harness run` (evaluation.harness.__main__.main), unchanged, with:
  - SKILLFORGE_LLM_BACKEND=fake and no --live, so the harness's own guard refuses any real call;
  - ai/'s FakeGateway installed with canned outputs for the two prompts the harness uses
    (evaluation/answer, evaluation/judge: the judge's scores name exactly that skill's rubric ids).
    The FakeGateway still loads and renders AI's real prompt files and checks input sizes;
  - a placeholder instructions file written into /work: NOT compiler output, it only fills the
    --instructions argument;
  - --out under /work/out, the only writable place.

Fake output is not evaluation evidence (ai/docs/ai/evaluation-harness.md): this proves that the
harness runs in the box, end to end, on the real immutable release, and writes its report where
the sandbox allows. It proves nothing about skill quality.

    python /opt/sandbox/fake_harness.py [--skill NAME ...] [--tar]

--tar: after the runs, write /work/out as a tar stream to stdout (all logs go to stderr), so the
host gets the reports without any host mount: `... --tar > fake-run.tar`.
"""

import argparse
import contextlib
import io
import json
import os
import sys
import tarfile
from pathlib import Path

RELEASE = Path("/app/ai/evaluation/benchmarks/seed/releases/1.0.0")
OUT = Path("/work/out")
INSTRUCTIONS = Path("/work/in")


def say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skill", action="append", help="default: every skill in the release")
    parser.add_argument("--release", type=Path, default=RELEASE)
    parser.add_argument("--tar", action="store_true")
    args = parser.parse_args()

    if os.environ.get("SKILLFORGE_LLM_BACKEND") != "fake":
        say("fake_harness: SKILLFORGE_LLM_BACKEND must be 'fake'")
        return 2
    keys = [k for k in os.environ if k.endswith("_API_KEY")]
    if keys:
        say(f"fake_harness: refusing to run with key variables set: {sorted(keys)}")
        return 2

    from core.llm import use_fake
    from core.llm.fake import FakeGateway
    from evaluation.harness.__main__ import main as harness_main
    from evaluation.harness.data import load_skill

    manifest = json.loads((args.release / "manifest.json").read_text(encoding="utf-8"))
    names = args.skill or [
        json.loads(line)["name"]
        for line in (args.release / "skills.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    OUT.mkdir(parents=True, exist_ok=False)
    INSTRUCTIONS.mkdir(parents=True, exist_ok=False)

    summary: dict[str, object] = {
        "mode": "fake (SKILLFORGE_LLM_BACKEND=fake, no --live): smoke check, not AI-16 evidence",
        "dataset": manifest["dataset"],
        "dataset_version": manifest["version"],
        "dataset_sha256": manifest["dataset_sha256"],
        "release": str(args.release),
        "skills": {},
    }
    failed = []
    for name in names:
        benchmark = load_skill(args.release, name)
        instructions = INSTRUCTIONS / name / "CLAUDE.md"
        instructions.parent.mkdir()
        instructions.write_text(
            f"# {benchmark.skill.title}\n\nFAKE PLACEHOLDER for the OPS-14 sandbox smoke run: "
            "not BE-09 compiler output.\n",
            encoding="utf-8",
        )
        fake = FakeGateway()
        fake.register("evaluation/answer", {"answer": f"Fake answer for {name} (sandbox smoke run)."})
        fake.register(
            "evaluation/judge",
            {
                "scores": [
                    {"rubric_id": item.id, "passed": index % 2 == 0, "rationale": "fake judge"}
                    for index, item in enumerate(benchmark.rubric)
                ]
            },
        )
        out = OUT / name
        argv = ["run", "--release", str(args.release), "--skill", name,
                "--instructions", str(instructions), "--out", str(out)]  # fmt: skip
        say(f"$ python -m evaluation.harness {' '.join(argv)}")
        printed = io.StringIO()
        with use_fake(fake), contextlib.redirect_stdout(printed):
            code = harness_main(argv)
        for line in printed.getvalue().splitlines():
            say(f"  {line}")
        report = json.loads((out / "report.json").read_text(encoding="utf-8"))
        calls = [c for c in fake.calls if c.kind == "complete"]
        row = {
            "exit_code": code,
            "status": report["status"],
            "live": report["live"],
            "prompts": f"{report['metrics']['completed']}/{report['metrics']['n']}",
            "fake_calls": len(calls),
            "usage_calls": report["usage"]["calls"],
            "cost_usd": report["usage"]["cost_usd"],
            "dataset_sha256_matches": report["dataset_sha256"] == manifest["dataset_sha256"],
            "files": sorted(p.name for p in out.iterdir()),
        }
        ok = (
            code == 0
            and report["status"] == "completed"
            and report["live"] is False
            and row["dataset_sha256_matches"]
            and len(calls) == 4 * report["metrics"]["n"]
            and report["usage"]["cost_usd"] == 0
        )
        row["ok"] = ok
        summary["skills"][name] = row  # type: ignore[index]
        say(f"{'PASS' if ok else 'FAIL'}  {name}: {row}")
        if not ok:
            failed.append(name)

    summary["passed"] = not failed
    summary["failed"] = failed
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    say(f"{len(names) - len(failed)}/{len(names)} skills ran to completion in fake mode")
    if args.tar:
        with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
            tar.add(OUT, arcname="out")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
