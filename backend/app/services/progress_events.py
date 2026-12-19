"""Server-Sent Events for design run progress."""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from starlette.concurrency import run_in_threadpool

from backend.app.pipeline.runner import TERMINAL_STATUSES


POLL_INTERVAL = 0.5
HEARTBEAT_INTERVAL = 15.0
STREAM_END_STATUSES = TERMINAL_STATUSES | {"needs_input", "awaiting_decision"}


def encode_event(
    event: str,
    data: dict[str, Any],
    event_id: int | None = None,
) -> str:
    prefix = f"id: {event_id}\n" if event_id is not None else ""
    payload = json.dumps(data, ensure_ascii=False, default=str)

    return f"{prefix}event: {event}\ndata: {payload}\n\n"


async def stream_progress(
    load_snapshot: Callable[[], dict[str, Any] | None],
    is_disconnected: Callable[[], Awaitable[bool]],
    cursor: int = 0,
) -> AsyncIterator[str]:
    previous_status = None
    loop = asyncio.get_running_loop()
    last_sent = loop.time()

    while not await is_disconnected():
        snapshot = await run_in_threadpool(load_snapshot)

        if snapshot is None:
            yield encode_event(
                "run_error",
                {"code": "run_not_found"},
            )
            return

        progress = snapshot["progress"]

        if cursor > len(progress):
            cursor = 0
            yield encode_event("reset", {"reason": "cursor_expired"}, 0)

        for index in range(cursor, len(progress)):
            yield encode_event(
                "progress",
                progress[index],
                index + 1,
            )
            last_sent = loop.time()

        cursor = len(progress)

        current_status = (
            snapshot["status"],
            snapshot["step"],
        )

        if current_status != previous_status:
            yield encode_event(
                "status",
                {
                    "status": snapshot["status"],
                    "step": snapshot["step"],
                },
            )
            previous_status = current_status
            last_sent = loop.time()

        if snapshot["status"] in STREAM_END_STATUSES:
            yield encode_event(
                "done",
                snapshot,
            )
            return

        if loop.time() - last_sent >= HEARTBEAT_INTERVAL:
            yield ": heartbeat\n\n"
            last_sent = loop.time()

        await asyncio.sleep(POLL_INTERVAL)
