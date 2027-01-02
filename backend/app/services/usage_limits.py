"""BE-13: Atomic per-user usage limits."""

import math
from typing import cast
from uuid import UUID

from fastapi import HTTPException
from redis.exceptions import RedisError

from backend.app.core.config import settings
from backend.app.queues import redis_connection


# KEYS: short window, long window. ARGV: their limits, then (optional, P1-1)
# their lengths in seconds, 60 and 86400 when left out (BE-13 passes none).
QUOTA_SCRIPT = """
local minute = tonumber(redis.call('GET', KEYS[1]) or '0')
local day = tonumber(redis.call('GET', KEYS[2]) or '0')

local minute_limit = tonumber(ARGV[1])
local day_limit = tonumber(ARGV[2])
local minute_window = tonumber(ARGV[3] or '60')
local day_window = tonumber(ARGV[4] or '86400')

if day >= day_limit then
    return {0, 2, math.max(1, redis.call('TTL', KEYS[2]))}
end

if minute >= minute_limit then
    return {0, 1, math.max(1, redis.call('TTL', KEYS[1]))}
end

local m = redis.call('INCR', KEYS[1])
local d = redis.call('INCR', KEYS[2])

if m == 1 then
    redis.call('EXPIRE', KEYS[1], minute_window)
end

if d == 1 then
    redis.call('EXPIRE', KEYS[2], day_window)
end

return {1, 0, 0}
"""


def quota_keys(user_id: UUID) -> tuple[str, str]:
    prefix = f"skillforge:be13:{{{user_id}}}"

    return (
        f"{prefix}:minute",
        f"{prefix}:day",
    )


def validate_limits() -> None:
    if settings.USER_REQUESTS_PER_MINUTE <= 0:
        raise ValueError("Minute quota must be positive")

    if settings.USER_REQUESTS_PER_DAY <= 0:
        raise ValueError("Daily quota must be positive")

    budget = settings.USER_SKILL_BUDGET_USD

    if not math.isfinite(budget) or budget <= 0:
        raise ValueError("Skill budget must be positive")


def enforce_user_quota(user_id: UUID) -> None:
    validate_limits()

    minute_key, day_key = quota_keys(user_id)

    try:
        result = cast(
            list[int],
            redis_connection.eval(
                QUOTA_SCRIPT,
                2,
                minute_key,
                day_key,
                settings.USER_REQUESTS_PER_MINUTE,
                settings.USER_REQUESTS_PER_DAY,
            ),
        )

    except RedisError as exc:
        raise HTTPException(
            status_code=503,
            detail="Usage limit service unavailable. Try again later.",
        ) from exc

    allowed, reason, retry_after = result

    if allowed:
        return

    message = (
        "Daily usage quota exceeded."
        if reason == 2
        else "Request rate limit exceeded."
    )

    raise HTTPException(
        status_code=429,
        detail=message,
        headers={
            "Retry-After": str(max(1, retry_after)),
        },
    )


def resolve_skill_budget(
    requested: object = None,
    ai_limit: float | None = None,
) -> float:
    validate_limits()

    budget = settings.USER_SKILL_BUDGET_USD

    for value in (requested, ai_limit):
        if value is None:
            continue

        if isinstance(value, bool) or not isinstance(
            value, (int, float)
        ):
            raise ValueError("Invalid skill budget")

        if not math.isfinite(value) or value <= 0:
            raise ValueError("Skill budget must be positive")

        budget = min(budget, float(value))

    return budget
