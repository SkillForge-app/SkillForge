from __future__ import annotations

import math

from backend.app.core.structured_logging import log_event


_ALLOWED_JOB_TYPES = frozenset({
    "design",
    "compilation",
    "benchmark",
})

_ALLOWED_STATUSES = frozenset({
    "completed",
    "failed",
    "needs_input",
    "blocked",
    "retry_later",
    "timeout",
    "queued",
    "skipped",
})


def record_job_execution(
    job_type: str,
    status: str,
    duration_seconds: float,
    cost_usd: float | None = None,
    *,
    platform: str = "unknown",
) -> None:
    if platform not in {
        "claude_code", "codex", "multi", "unknown"
    }:
        raise ValueError("Unsupported job platform")

    if job_type not in _ALLOWED_JOB_TYPES:
        raise ValueError("Unsupported job type")

    if status not in _ALLOWED_STATUSES:
        raise ValueError("Unsupported job status")

    if not math.isfinite(duration_seconds) or duration_seconds < 0:
        raise ValueError("Invalid job duration")

    if cost_usd is not None:
        if not math.isfinite(cost_usd) or cost_usd < 0:
            raise ValueError("Invalid job cost")

        log_event(
            "job_execution",
            job_type=job_type,
            status=status,
            platform=platform,
            duration_seconds=duration_seconds,
            cost_usd=cost_usd,
        )
    else:
        log_event(
            "job_execution",
            job_type=job_type,
            status=status,
            platform=platform,
            duration_seconds=duration_seconds,
        )
