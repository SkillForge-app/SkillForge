"""Validate internal frontend redirects."""

from urllib.parse import unquote, urlsplit

DEFAULT_RETURN_TO = "/skills/new"


def safe_return_to(value: str | None) -> str:
    if not value or len(value) > 2048:
        return DEFAULT_RETURN_TO

    decoded = value

    for _ in range(5):
        if (
            not decoded.startswith("/")
            or decoded.startswith("//")
            or "\\" in decoded
            or any(
                ord(c) < 32 or ord(c) == 127
                for c in decoded
            )
        ):
            return DEFAULT_RETURN_TO

        try:
            parts = urlsplit(decoded)
        except ValueError:
            return DEFAULT_RETURN_TO

        if any(
            segment in {".", ".."}
            for segment in parts.path.split("/")
        ):
            return DEFAULT_RETURN_TO

        if parts.scheme or parts.netloc:
            return DEFAULT_RETURN_TO

        if parts.path == "/api" or parts.path.startswith("/api/"):
            return DEFAULT_RETURN_TO

        next_value = unquote(decoded)

        if next_value == decoded:
            return value

        decoded = next_value

    return DEFAULT_RETURN_TO
