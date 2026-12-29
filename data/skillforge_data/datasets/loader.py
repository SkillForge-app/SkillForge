"""DE-10: load a frozen benchmark release of AI (`ai/evaluation/benchmarks/<name>/releases/<version>/`) and verify it.

AI's rule (ai/evaluation/benchmarks/dataset.py, `write_release` and `verify_release`), reproduced here exactly:

* `manifest.json` lists every file of the release except itself, with the sha256 of its bytes (`files`: path with `/`, hex digest);
* `dataset_sha256` = sha256 (UTF-8) of the text made of one line "<path>:<digest>" plus a newline per listed file, sorted by path
  (this includes README.md and `schemas/*.schema.json`, not manifest.json);
* a release is valid when every listed file exists and matches, no other file is in the folder, and `dataset_sha256` matches the list.

The loader reads each file once and hashes the same bytes it parses (no second read, no time-of-check gap). It uses no network and
keeps no state, so loading twice gives equal results. It refuses a missing, changed or unlisted file, a bad manifest and unsafe paths.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

MANIFEST = "manifest.json"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_VERSION = re.compile(r"^\d+\.\d+\.\d+$")


class DatasetError(Exception):
    """The release cannot be trusted: nothing from it should be stored."""


@dataclass(frozen=True)
class LoadedDataset:
    name: str
    version: str
    created: str
    dataset_sha256: str
    counts: dict[str, int]
    file_hashes: dict[str, str]                    # path -> sha256, as verified
    records: dict[str, tuple[dict[str, Any], ...]]  # `*.jsonl` path -> parsed lines


def compute_dataset_sha256(file_hashes: dict[str, str]) -> str:
    lines = "".join(f"{name}:{digest}\n" for name, digest in sorted(file_hashes.items()))
    return hashlib.sha256(lines.encode("utf-8")).hexdigest()


def _safe_name(name: str) -> str:
    path = PurePosixPath(name)
    if not name or "\\" in name or path.is_absolute() or ".." in path.parts or name == MANIFEST or path.as_posix() != name:
        raise DatasetError(f"unsafe file name in the manifest: {name!r}")
    return name


def _read_manifest(folder: Path) -> dict[str, Any]:
    try:
        manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise DatasetError(f"{folder}: {MANIFEST} is missing") from exc
    except (OSError, ValueError) as exc:
        raise DatasetError(f"{folder}: {MANIFEST} cannot be read: {exc}") from exc
    if not isinstance(manifest, dict):
        raise DatasetError(f"{MANIFEST} must be a JSON object")
    for key in ("dataset", "version", "created", "files", "dataset_sha256"):
        if key not in manifest:
            raise DatasetError(f"{MANIFEST} has no {key!r}")
    if not isinstance(manifest["dataset"], str) or not manifest["dataset"]:
        raise DatasetError("dataset must be a non-empty string")
    if not isinstance(manifest["version"], str) or not _VERSION.match(manifest["version"]):
        raise DatasetError("version must be MAJOR.MINOR.PATCH")
    if not isinstance(manifest["dataset_sha256"], str) or not _SHA256.match(manifest["dataset_sha256"]):
        raise DatasetError("dataset_sha256 must be 64 lower-case hex characters")
    files = manifest["files"]
    if not isinstance(files, dict) or not files:
        raise DatasetError("files must be a non-empty object")
    for name, digest in files.items():
        _safe_name(name)
        if not isinstance(digest, str) or not _SHA256.match(digest):
            raise DatasetError(f"the sha256 of {name} must be 64 lower-case hex characters")
    return manifest


def load_release(folder: str | Path, *, expected_sha256: str | None = None) -> LoadedDataset:
    """Verify and load one release folder. `expected_sha256`: a value the caller already trusts (for example the one recorded earlier)."""
    folder = Path(folder)
    if not folder.is_dir():
        raise DatasetError(f"release folder not found: {folder}")
    manifest = _read_manifest(folder)
    listed: dict[str, str] = manifest["files"]

    present = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file() and p.name != MANIFEST}
    extra = sorted(present - set(listed))
    if extra:
        raise DatasetError(f"files not listed in {MANIFEST}: {extra}")

    contents: dict[str, bytes] = {}
    for name, digest in sorted(listed.items()):
        try:
            body = (folder / name).read_bytes()
        except OSError as exc:
            raise DatasetError(f"{name}: listed in {MANIFEST} but missing or unreadable") from exc
        if hashlib.sha256(body).hexdigest() != digest:
            raise DatasetError(f"{name}: sha256 differs from the manifest (the file changed after the release)")
        contents[name] = body

    computed = compute_dataset_sha256(listed)
    if computed != manifest["dataset_sha256"]:
        raise DatasetError("dataset_sha256 in the manifest does not match the listed files")
    if expected_sha256 is not None and computed != expected_sha256:
        raise DatasetError(f"dataset_sha256 {computed} is not the expected {expected_sha256}")

    records: dict[str, tuple[dict[str, Any], ...]] = {}
    for name, body in contents.items():
        if not name.endswith(".jsonl"):
            continue
        rows = []
        for number, line in enumerate(body.decode("utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError as exc:
                raise DatasetError(f"{name}:{number}: not valid JSON") from exc
            if not isinstance(row, dict):
                raise DatasetError(f"{name}:{number}: a record must be a JSON object")
            rows.append(row)
        records[name] = tuple(rows)

    counts = manifest.get("counts", {})
    return LoadedDataset(
        name=manifest["dataset"], version=manifest["version"], created=str(manifest["created"]), dataset_sha256=computed,
        counts={k: v for k, v in counts.items() if isinstance(v, int)} if isinstance(counts, dict) else {},
        file_hashes=dict(listed), records=records,
    )
