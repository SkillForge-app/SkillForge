"""Backend's compiler and package validator (BE-09), run from a `git archive` of one commit.

Backend's code never runs in this process: each call is a subprocess with this interpreter, its
working folder the extracted tree, and the sandbox environment (reproduce/sandbox.py: an
allowlisted environment with no key and no HTTP). So a live run's OPENROUTER_API_KEY never
reaches it.
"""

import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from evaluation.reproduce.registry import TEMP_ROOT
from evaluation.reproduce.sandbox import sandbox_env

_SCRIPT = r"""
import json, sys
from backend.app.compiler.compilers.claude_compiler import ClaudeCompiler
from backend.app.compiler.package_validator import PackageValidationError, validate_package
request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
if request["mode"] == "compile":
    try:
        out = {"files": ClaudeCompiler().compile(request["spec"]), "error": None}
    except Exception as exc:  # the compiler validates the spec and the package itself
        out = {"files": None, "error": f"{type(exc).__name__}: {exc}"}
else:
    try:
        validate_package(request["files"], request["platform"])
        out = {"ok": True, "error": None}
    except PackageValidationError as exc:
        out = {"ok": False, "error": str(exc)}
sys.stdout.buffer.write(json.dumps(out).encode("utf-8"))
"""


class BackendError(RuntimeError):
    pass


def resolve(repo: Path, ref: str) -> str:
    out = subprocess.run(
        ["git", "rev-parse", "--verify", f"{ref}^{{commit}}"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    if out.returncode != 0:
        raise BackendError(f"{ref} is not a commit in this clone")
    return out.stdout.strip()


@contextmanager
def backend_tree(repo: Path, ref: str) -> Iterator[tuple[Path, str]]:
    """(the extracted repo root holding backend/, the full commit). Removed afterwards."""
    commit = resolve(repo, ref)
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="ai15-backend-", dir=TEMP_ROOT))
    try:
        tar = subprocess.run(
            ["git", "-c", "core.autocrlf=false", "archive", "--format=tar", commit, "backend"],
            cwd=repo,
            capture_output=True,
        )
        if tar.returncode != 0:
            raise BackendError(f"git archive of backend/ at {commit[:12]} failed")
        with tarfile.open(fileobj=io.BytesIO(tar.stdout)) as archive:
            archive.extractall(folder, filter="data")
        yield folder, commit
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _call(tree: Path, request: Mapping[str, Any]) -> dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, "-c", _SCRIPT],
        cwd=tree,
        input=json.dumps(request).encode("utf-8"),
        capture_output=True,
        env=sandbox_env(extra={"PYTHONPATH": str(tree), "PYTHONDONTWRITEBYTECODE": "1"}),
    )
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-1:]
        raise BackendError(f"Backend subprocess failed: {' '.join(tail)}")
    result: dict[str, Any] = json.loads(proc.stdout.decode("utf-8"))
    return result


def compile_claude(tree: Path, spec: Mapping[str, Any]) -> dict[str, str]:
    """ClaudeCompiler().compile(spec): {relative path: text}."""
    out = _call(tree, {"mode": "compile", "spec": spec})
    if out["error"] is not None:
        raise BackendError(f"compile failed: {out['error']}")
    files: dict[str, str] = out["files"]
    return files


def validate(tree: Path, files: Mapping[str, str], platform: str) -> str | None:
    """Backend's validate_package: None when the package passes, else its message."""
    out = _call(tree, {"mode": "validate", "files": dict(files), "platform": platform})
    return None if out["ok"] else str(out["error"])


def write_package(root: Path, files: Mapping[str, str]) -> None:
    """Write a compiled package byte for byte (UTF-8, line endings as the compiler gave them)."""
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))


def read_package(root: Path) -> dict[str, str]:
    """A package folder as Backend's validator takes it: {posix path: text}, bytes unchanged."""
    return {
        p.relative_to(root).as_posix(): p.read_bytes().decode("utf-8")
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


__all__ = [
    "BackendError",
    "backend_tree",
    "compile_claude",
    "read_package",
    "resolve",
    "validate",
    "write_package",
]
