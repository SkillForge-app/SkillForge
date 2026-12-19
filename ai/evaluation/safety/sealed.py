"""The sealed hold-out is run once (LABELLING.md, "The hold-out is sealed").

`run --set holdout --live` asks `recorded_holdout_runs` first. When the experiment registry already
lists a hold-out run on the same hold-out file, the run is refused unless `--rerun-reason` is
given. The reason is then written into the report, and `reproduce check` requires the registry
entry to carry the same text.

What counts as the same hold-out run:
- the registered report has `holdout_*` sets;
- its `data_sources` record the hold-out's current sha256-lf. Every report records the hash of
  every safety file, so the hash alone would also match a dev2 run.

Only hashes, set names and the registry are read here. No hold-out item is opened or printed.
"""

from pathlib import Path
from typing import Any

from evaluation.common import text_sha256
from evaluation.reproduce.registry import AI_DIR, Registry, load_registry
from evaluation.reproduce.strict import loads_unique
from evaluation.safety.data import FILES


def holdout_sha256() -> str:
    """The hold-out file's sha256-lf, as each report's `data_sources` records it."""
    return text_sha256(FILES["holdout"])


def is_holdout_run(report: Any, sha256: str) -> bool:
    if not isinstance(report, dict):
        return False
    sets = report.get("sets")
    sources = report.get("data_sources")
    ran_holdout = isinstance(sets, dict) and any(str(s).startswith("holdout_") for s in sets)
    same_file = isinstance(sources, list) and any(
        isinstance(s, dict) and s.get("sha256") == sha256 for s in sources
    )
    return ran_holdout and same_file


def recorded_holdout_runs(
    sha256: str, registry: Registry | None = None, repo: Path | None = None
) -> list[str]:
    """The ids of registered entries whose report is a run of the hold-out with this sha256.

    A report that is not on this branch yet (pending merge) is skipped. A report that does not
    parse raises, so the guard never passes silently."""
    registry = registry if registry is not None else load_registry()
    repo = repo if repo is not None else AI_DIR.parent
    found = []
    for entry in registry.experiments:
        path = repo / entry.report
        if not entry.report.endswith(".json") or not path.is_file():
            continue
        if is_holdout_run(loads_unique(path.read_text(encoding="utf-8")), sha256):
            found.append(entry.id)
    return found


__all__ = ["holdout_sha256", "is_holdout_run", "recorded_holdout_runs"]
