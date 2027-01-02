import math
import re
import os
from collections.abc import Mapping
from urllib.parse import urlsplit

from sqlalchemy.engine import make_url


class ProductionConfigurationError(RuntimeError):
    """Invalid deployment configuration."""


def validate_production_configuration(
    environ: Mapping[str, str] | None = None,
) -> None:
    env = os.environ if environ is None else environ

    app_env = env.get(
        "APP_ENV", "development"
    ).strip().lower()

    if app_env not in {
        "development",
        "test",
        "staging",
        "production",
    }:
        raise ProductionConfigurationError(
            "Invalid APP_ENV"
        )

    if app_env not in {"staging", "production"}:
        return

    errors: list[str] = []

    preview_regex = env.get(
        "PREVIEW_ALLOWED_ORIGIN_REGEX", ""
    ).strip()

    if preview_regex:
        if app_env == "production":
            errors.append(
                "PREVIEW_ALLOWED_ORIGIN_REGEX must be empty in production"
            )
        elif app_env == "staging":
            try:
                re.compile(preview_regex)
            except re.error:
                errors.append(
                    "PREVIEW_ALLOWED_ORIGIN_REGEX is invalid"
                )

    if env.get("DEBUG", "false").strip().lower() != "false":
        errors.append("DEBUG must be false")

    # P1-1: sign-in limits stay on where real users sign in.
    if env.get("AUTH_RATE_LIMIT_ENABLED", "true").strip().lower() == "false":
        errors.append("AUTH_RATE_LIMIT_ENABLED must not be false")

    for name in (
        "DATABASE_URL",
        "REDIS_URL",
        "PUBLIC_BASE_URL",
        "JWT_SECRET_KEY",
        "SESSION_SECRET_KEY",
    ):
        if not env.get(name, "").strip():
            errors.append(f"{name} is required")

    for name in (
        "JWT_SECRET_KEY",
        "SESSION_SECRET_KEY",
    ):
        value = env.get(name, "")

        if (
            len(value.encode("utf-8")) < 32
            or len(value.strip()) < 32
        ):
            errors.append(
                f"{name} must contain at least 32 bytes"
            )

    jwt_secret = env.get("JWT_SECRET_KEY", "")
    session_secret = env.get("SESSION_SECRET_KEY", "")

    if jwt_secret and jwt_secret == session_secret:
        errors.append(
            "JWT and session secrets must be different"
        )

    for name in (
        "DATABASE_URL",
        "REDIS_URL",
        "PUBLIC_BASE_URL",
    ):
        if any(
            character.isspace()
            for character in env.get(name, "")
        ):
            errors.append(f"{name} contains whitespace")

    try:
        public_url = urlsplit(
            env.get("PUBLIC_BASE_URL", "")
        )

        port = public_url.port

        if (
            public_url.scheme != "https"
            or not public_url.hostname
            or public_url.username is not None
            or public_url.password is not None
            or public_url.query
            or public_url.fragment
            or public_url.path not in {"", "/"}
            or port == 0
        ):
            errors.append(
                "PUBLIC_BASE_URL must be an HTTPS origin"
            )

    except ValueError:
        errors.append("PUBLIC_BASE_URL is invalid")

    try:
        database_url = make_url(
            env.get("DATABASE_URL", "")
        )

        if (
            database_url.drivername != "postgresql+psycopg"
            or not database_url.host
            or not database_url.database
            or (
                database_url.port is not None
                and not 1 <= database_url.port <= 65535
            )
        ):
            errors.append(
                "DATABASE_URL must identify a PostgreSQL database"
            )

    except Exception:
        errors.append("DATABASE_URL is invalid")

    try:
        redis_url = urlsplit(
            env.get("REDIS_URL", "")
        )

        if (
            redis_url.scheme not in {"redis", "rediss"}
            or not redis_url.hostname
            or redis_url.port == 0
            or redis_url.fragment
        ):
            errors.append("REDIS_URL is invalid")

        path = redis_url.path

        if path not in {"", "/"}:
            database = path.removeprefix("/")

            if not database.isascii() or not database.isdigit():
                errors.append("REDIS_URL database is invalid")

    except ValueError:
        errors.append("REDIS_URL is invalid")

    for provider in ("GITHUB", "GOOGLE"):
        client_id = env.get(
            f"{provider}_CLIENT_ID", ""
        ).strip()

        client_secret = env.get(
            f"{provider}_CLIENT_SECRET", ""
        ).strip()

        if bool(client_id) != bool(client_secret):
            errors.append(
                f"{provider} OAuth configuration is incomplete"
            )

    integer_settings = {
        "AUTH_LOGIN_PER_IP_PER_MINUTE": 30,
        "AUTH_LOGIN_PER_IP_PER_DAY": 1000,
        "AUTH_LOGIN_PER_EMAIL_PER_MINUTE": 10,
        "AUTH_LOGIN_PER_EMAIL_PER_DAY": 100,
        "AUTH_REGISTER_PER_IP_PER_MINUTE": 20,
        "AUTH_REGISTER_PER_IP_PER_DAY": 200,
        "AUTH_REGISTER_PER_EMAIL_PER_MINUTE": 5,
        "AUTH_REGISTER_PER_EMAIL_PER_DAY": 20,
        "AUTH_DELETE_PER_USER_PER_MINUTE": 5,
        "AUTH_DELETE_PER_USER_PER_DAY": 20,
        "JWT_ACCESS_TOKEN_EXPIRE_MINUTES": 30,
        "JOB_MAX_ATTEMPTS": 3,
        "JOB_TIMEOUT_SECONDS": 300,
        "DESIGN_JOB_TIMEOUT_SECONDS": 900,
        "BENCHMARK_JOB_TIMEOUT_SECONDS": 1800,
        "JOB_RETRY_DELAY_SECONDS": 10,
        "JOB_RETRY_MAX_DELAY_SECONDS": 30,
    }

    parsed: dict[str, int] = {}

    for name, default in integer_settings.items():
        try:
            numeric_value = int(env.get(name, str(default)))

            if numeric_value <= 0:
                raise ValueError

            parsed[name] = numeric_value

        except ValueError:
            errors.append(
                f"{name} must be a positive integer"
            )

    retry_delay = parsed.get("JOB_RETRY_DELAY_SECONDS")
    retry_max = parsed.get("JOB_RETRY_MAX_DELAY_SECONDS")

    if (
        retry_delay is not None
        and retry_max is not None
        and retry_max < retry_delay
    ):
        errors.append(
            "JOB_RETRY_MAX_DELAY_SECONDS must not be "
            "less than JOB_RETRY_DELAY_SECONDS"
        )

    try:
        interval = float(
            env.get("JOB_POLL_INTERVAL_SECONDS", "3")
        )

        if not math.isfinite(interval) or interval <= 0:
            raise ValueError

    except ValueError:
        errors.append(
            "JOB_POLL_INTERVAL_SECONDS must be positive and finite"
        )

    if errors:
        raise ProductionConfigurationError(
            "Invalid deployment configuration: "
            + "; ".join(errors)
        )
