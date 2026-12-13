"""Bounded platform classification for operational telemetry."""

from collections.abc import Iterable


def classify_platform(
    targets: Iterable[str] | str | None,
) -> str:
    """Classify targets without exposing arbitrary metric labels."""
    if targets is None:
        return "unknown"

    if isinstance(targets, str):
        targets = [targets]

    aliases = {
        "claude": "claude_code",
        "claude_code": "claude_code",
        "codex": "codex",
    }

    platforms: set[str] = set()

    for target in targets:
        if not isinstance(target, str):
            return "unknown"

        normalized = aliases.get(target.strip().lower())

        if normalized is None:
            return "unknown"

        platforms.add(normalized)

    if not platforms:
        return "unknown"

    if len(platforms) > 1:
        return "multi"

    return next(iter(platforms))
