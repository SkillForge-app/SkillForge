from __future__ import annotations

import json
import logging
import math
import sys
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from opentelemetry import trace


LOGGER_NAME = "skillforge.backend"

_ALLOWED_EVENTS = frozenset({
    "job_execution",
    "job_started",
    "job_finished",
    "job_failed",
    "http_request",
    "backend_event",
})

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
    "running",
    "skipped",
})

_ALLOWED_METHODS = frozenset({
    "GET", "POST", "PUT", "PATCH",
    "DELETE", "HEAD", "OPTIONS",
})


def _safe_fields(fields: dict[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}

    for key, value in fields.items():
        if key == "job_type" and isinstance(value, str):
            if value in _ALLOWED_JOB_TYPES:
                safe[key] = value

        elif key == "platform" and isinstance(value, str):
            if value in {
                "claude_code", "codex", "multi", "unknown"
            }:
                safe[key] = value

        elif key == "status" and isinstance(value, str):
            if value in _ALLOWED_STATUSES:
                safe[key] = value

        elif key == "job_id" and isinstance(value, str):
            try:
                safe[key] = str(UUID(value))
            except ValueError:
                continue

        elif key in {"duration_seconds", "cost_usd"}:
            if type(value) in (int, float):
                if math.isfinite(value) and value >= 0:
                    safe[key] = value

        elif key == "attempt" and type(value) is int:
            if value >= 1:
                safe[key] = value

        elif key == "status_code" and type(value) is int:
            if 100 <= value <= 599:
                safe[key] = value

        elif key == "method" and isinstance(value, str):
            if value in _ALLOWED_METHODS:
                safe[key] = value

    return safe


class StructuredFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        context = trace.get_current_span().get_span_context()

        event = getattr(record, "event_name", "backend_event")

        if not isinstance(event, str) or event not in _ALLOWED_EVENTS:
            event = "backend_event"

        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": LOGGER_NAME,
            "event": event,
        }

        if context.is_valid:
            payload["trace_id"] = format(context.trace_id, "032x")
            payload["span_id"] = format(context.span_id, "016x")

        fields = getattr(record, "event_fields", {})

        safe_fields = (
            _safe_fields(fields)
            if isinstance(fields, dict)
            else {}
        )

        payload["record"] = {
            "event": event,
            **safe_fields,
        }

        if event == "job_execution":
            payload["record_type"] = "BackendJobExecution"

        return json.dumps(
            payload,
            ensure_ascii=False,
            allow_nan=False,
        )


def configure_structured_logging() -> logging.Logger:
    logger = logging.getLogger(LOGGER_NAME)

    if not any(
        isinstance(handler.formatter, StructuredFormatter)
        for handler in logger.handlers
    ):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(StructuredFormatter())
        logger.addHandler(handler)

    logger.setLevel(logging.INFO)
    logger.propagate = False

    return logger


def log_event(
    event: str,
    *,
    level: int = logging.INFO,
    **fields: Any,
) -> None:
    try:
        logger = configure_structured_logging()

        logger.log(
            level,
            "backend_event",
            extra={
                "event_name": event,
                "event_fields": fields,
            },
        )
    except Exception:
        # Observability must not interrupt application execution.
        return
