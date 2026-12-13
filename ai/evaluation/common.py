"""Helpers shared by the evaluation tools (analyzer, safety, ...)."""

import asyncio
import hashlib
import json
import os
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Generic, Literal, TypeVar

from dotenv import load_dotenv

from core.llm import load_config, load_prompt
from core.llm.config import key_env_for
from core.llm.gateway import BACKEND_ENV

I = TypeVar("I")  # noqa: E741
R = TypeVar("R")

AI_ROOT = Path(__file__).resolve().parents[1]


def git_provenance() -> dict[str, str | bool]:
    """Return repository provenance, using `unknown` when Git is unavailable."""
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=AI_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=normal"],
            cwd=AI_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return {"code_commit": "unknown", "working_tree_dirty": "unknown"}
    return {
        "code_commit": commit.stdout.strip()
        if commit.returncode == 0 and commit.stdout.strip()
        else "unknown",
        "working_tree_dirty": bool(status.stdout.strip())
        if status.returncode == 0
        else "unknown",
    }


@dataclass(frozen=True)
class Outcome(Generic[I, R]):
    item: I
    result: R | None
    error: str | None  # exception class name; any failure counts as a wrong answer
    latency_ms: float


async def run_all(
    items: Sequence[I],
    fn: Callable[[I], Awaitable[R]],
    *,
    concurrency: int = 4,
    on_done: Callable[[Outcome[I, R]], None] | None = None,
) -> list[Outcome[I, R]]:
    """Run `fn` on every item, at most `concurrency` at a time. Errors are recorded, not raised.

    `on_done` is called with each outcome as soon as it is known (e.g. to save it to disk, so a
    crash later in the run loses nothing)."""
    gate = asyncio.Semaphore(concurrency)

    async def one(item: I) -> Outcome[I, R]:
        async with gate:
            start = time.perf_counter()
            try:
                result: R | None = await fn(item)
                error = None
            except Exception as exc:
                result, error = None, type(exc).__name__
            outcome = Outcome(item, result, error, (time.perf_counter() - start) * 1000)
            if on_done is not None:
                on_done(outcome)
            return outcome

    return list(await asyncio.gather(*(one(i) for i in items)))


def model_for(prompt_id: str) -> str:
    return load_config().role(load_prompt(prompt_id).meta.model_role).model


def live_guard(live: bool, prompt_id: str) -> int | None:
    """Refuse real (paid) model calls unless --live is given and the provider key is set.

    Returns an exit code when the run must stop, or None when it may go ahead.
    """
    backend = os.environ.get(BACKEND_ENV, "litellm").strip().lower()
    if not live:
        if backend != "fake":
            print(
                "refusing to call a real model without --live (it costs money). "
                f"For a smoke test set {BACKEND_ENV}=fake.",
                file=sys.stderr,
            )
            return 2
        return None
    if backend == "fake":
        print(f"--live cannot be used with {BACKEND_ENV}=fake", file=sys.stderr)
        return 2
    load_dotenv(AI_ROOT / ".env", override=False)
    model = model_for(prompt_id)
    key = key_env_for(model)
    if key and not os.environ.get(key):
        print(f"--live needs {key} for {model} (env var or ai/.env)", file=sys.stderr)
        return 2
    return None


# ------------------------------------------------------------------ data hashes (AI-25)

# How data-file hashes in reports are computed. A text file's hash is taken on its content with
# CRLF turned into LF, so a Windows checkout (core.autocrlf) and a Linux one give the same hash.
# Report entries written since 2026-11-25 say so with "hash": HASH_SCHEME. Older entries have
# no "hash" field: they are "legacy", hashed on the raw bytes of whatever checkout ran them.
HASH_SCHEME = "sha256-lf"
LegacyMatch = Literal["sha256-lf", "legacy-crlf", "legacy-raw"]


def text_sha256(source: Path | bytes) -> str:
    """sha256 of a text file (or its bytes) with CRLF normalised to LF."""
    data = source.read_bytes() if isinstance(source, Path) else source
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def match_recorded_hash(
    recorded: str, content: bytes, scheme: str | None = None
) -> LegacyMatch | None:
    """Which form of `content` gives the `recorded` hash, or None if none does.

    With scheme HASH_SCHEME only the LF form counts. A legacy entry (no scheme) also matches the
    CRLF form (a Windows checkout) or the raw bytes, so old reports stay verifiable unchanged.
    """
    lf = content.replace(b"\r\n", b"\n")
    if hashlib.sha256(lf).hexdigest() == recorded:
        return "sha256-lf"
    if scheme == HASH_SCHEME:
        return None
    if hashlib.sha256(lf.replace(b"\n", b"\r\n")).hexdigest() == recorded:
        return "legacy-crlf"
    if hashlib.sha256(content).hexdigest() == recorded:
        return "legacy-raw"
    return None


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a proportion; (0, 1) when there is nothing to measure."""
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def write_new_files(out_dir: Path, stem: str, contents: dict[str, str]) -> tuple[Path, ...]:
    """Write one report's files ({suffix: text}) under a name no earlier report uses.

    The name is `<stem>`, else `<stem>-2`, `<stem>-3`, ...: a file a person has reviewed is
    never overwritten. Files are created exclusively, so even two runs at once cannot clash.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        name = stem if n == 1 else f"{stem}-{n}"
        paths = tuple(out_dir / f"{name}{suffix}" for suffix in contents)
        if not any(p.exists() for p in paths):
            try:
                for path, text in zip(paths, contents.values(), strict=True):
                    with path.open("x", encoding="utf-8", newline="\n") as f:
                        f.write(text)
                return paths
            except FileExistsError:
                pass  # another run took this name between the check and the write
        n += 1


@dataclass(frozen=True)
class ReportFiles:
    """Where one evaluation run went."""

    md: Path
    json: Path
    run: Path  # the raw per-call outputs: runs/<UTC time>/, ignored by Git


def output_dirs(
    live: bool, out: Path | None, runs: Path | None, *, reports_dir: Path, runs_dir: Path
) -> tuple[Path, Path]:
    """(folder for the report, folder for this run's raw outputs).

    Only live runs are results, so only they go to the tracked reports/ folder. A fake smoke run
    keeps its report next to its raw outputs, where Git never sees it. `out` overrides both.
    """
    run_dir = (runs or runs_dir) / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return out or (reports_dir if live else run_dir), run_dir


def write_eval_report(
    stem: str, markdown: str, data: dict[str, Any], *, reports_dir: Path, run_dir: Path
) -> ReportFiles:
    """Write `<stem>.md` and `<stem>.json` without overwriting an earlier report (see
    write_new_files). The JSON names the run folder that holds the raw outputs."""
    md, js = write_new_files(
        reports_dir,
        stem,
        {
            ".md": markdown,
            ".json": json.dumps({**data, "run": run_dir.name}, indent=2, ensure_ascii=False) + "\n",
        },
    )
    return ReportFiles(md, js, run_dir)
