import os
from pathlib import Path
from urllib.parse import urlsplit

from backend.app.core.production_config import (
    validate_production_configuration,
)


validate_production_configuration()



class Settings:
    APP_NAME = os.getenv("APP_NAME", "AgentForge Backend")
    APP_VERSION = os.getenv("APP_VERSION", "0.1.0")
    DEBUG = os.getenv("DEBUG", "false").lower() == "true"
    APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
    REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

    ARTIFACTS_DIR = Path(
        os.getenv(
            "ARTIFACTS_DIR",
            str(Path(__file__).resolve().parents[2] / "artifacts"),
        )
    )

    # JWT Configuration
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "")
    JWT_ALGORITHM = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES = int(
        os.getenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "30")
    )
    JWT_ISSUER = os.getenv("JWT_ISSUER", "skillforge")
    JWT_AUDIENCE = os.getenv("JWT_AUDIENCE", "skillforge-api")

    # GitHub OAuth
    GITHUB_CLIENT_ID = os.getenv("GITHUB_CLIENT_ID", "")
    GITHUB_CLIENT_SECRET = os.getenv("GITHUB_CLIENT_SECRET", "")

    # Google OAuth
    GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "")
    GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "")

    # OAuth Session Configuration
    SESSION_SECRET_KEY = os.getenv("SESSION_SECRET_KEY", "")

    PUBLIC_BASE_URL = os.getenv(
        "PUBLIC_BASE_URL",
        "http://localhost:3000" if DEBUG else "",
    )
    # Trusted browser preview origins (staging only).
    PREVIEW_ALLOWED_ORIGIN_REGEX = os.getenv(
        "PREVIEW_ALLOWED_ORIGIN_REGEX", ""
    ).strip()

    # Object storage configuration
    PACKAGE_STORAGE_ENABLED = os.getenv(
        "PACKAGE_STORAGE_ENABLED", "false"
    ).strip().lower() == "true"

    S3_ENDPOINT = os.getenv("S3_ENDPOINT", "")
    S3_ACCESS_KEY = os.getenv("S3_ACCESS_KEY", "")
    S3_SECRET_KEY = os.getenv("S3_SECRET_KEY", "")
    S3_REGION = os.getenv("S3_REGION", "us-east-1")
    S3_PUBLIC_ENDPOINT = os.getenv("S3_PUBLIC_ENDPOINT", "")

    def validate_storage_settings(
        self, *, required: bool = False
    ) -> None:
        if not self.PACKAGE_STORAGE_ENABLED and not required:
            return

        missing = [
            name
            for name in (
                "S3_ENDPOINT",
                "S3_ACCESS_KEY",
                "S3_SECRET_KEY",
                "S3_REGION",
            )
            if not getattr(self, name).strip()
        ]

        if missing:
            raise ValueError(
                "Missing storage configuration: "
                + ", ".join(missing)
            )

        for name in ("S3_ENDPOINT", "S3_PUBLIC_ENDPOINT"):
            value = getattr(self, name)

            if not value and name == "S3_PUBLIC_ENDPOINT":
                continue

            try:
                parsed = urlsplit(value)
                valid = (
                    parsed.scheme in {"http", "https"}
                    and bool(parsed.hostname)
                    and parsed.username is None
                    and parsed.password is None
                    and not parsed.query
                    and not parsed.fragment
                    and parsed.path in {"", "/"}
                )
                _ = parsed.port
            except ValueError:
                valid = False

            if not valid:
                raise ValueError(f"Invalid {name}")

        if self.APP_ENV == "production":
            public_endpoint = (
                self.S3_PUBLIC_ENDPOINT or self.S3_ENDPOINT
            )

            if urlsplit(public_endpoint).scheme != "https":
                raise ValueError(
                    "Production storage download endpoint requires HTTPS."
                )


    # BE-22: Live evaluation requires explicit enablement
    EVALUATION_LIVE_ENABLED = os.getenv(
        "EVALUATION_LIVE_ENABLED", "false"
    ).strip().lower() == "true"

    # BE-22: Optimization configuration
    OPTIMIZATION_ENABLED = os.getenv(
        "OPTIMIZATION_ENABLED", "false"
    ).strip().lower() == "true"

    OPTIMIZATION_PRIORITIES_FILE = os.getenv(
        "OPTIMIZATION_PRIORITIES_FILE", ""
    )

    OPTIMIZATION_JOB_TIMEOUT_SECONDS = int(
        os.getenv("OPTIMIZATION_JOB_TIMEOUT_SECONDS", "300")
    )

    if OPTIMIZATION_JOB_TIMEOUT_SECONDS <= 0:
        raise ValueError(
            "OPTIMIZATION_JOB_TIMEOUT_SECONDS must be positive."
        )

    # BE-13: Usage limits
    USER_REQUESTS_PER_MINUTE = int(
        os.getenv("USER_REQUESTS_PER_MINUTE", "5")
    )

    USER_REQUESTS_PER_DAY = int(
        os.getenv("USER_REQUESTS_PER_DAY", "30")
    )

    USER_SKILL_BUDGET_USD = float(
        os.getenv("USER_SKILL_BUDGET_USD", "0.50")
    )

    # P1-1: sign-in and sign-up limits, per client IP and per email, counted
    # in Redis (services/auth_rate_limit.py). Fails closed: Redis down = 503.
    # production_config.py refuses AUTH_RATE_LIMIT_ENABLED=false in staging
    # and production.
    AUTH_RATE_LIMIT_ENABLED = os.getenv(
        "AUTH_RATE_LIMIT_ENABLED", "true"
    ).strip().lower() != "false"

    AUTH_LOGIN_PER_IP_PER_MINUTE = int(
        os.getenv("AUTH_LOGIN_PER_IP_PER_MINUTE", "30")
    )
    AUTH_LOGIN_PER_IP_PER_DAY = int(
        os.getenv("AUTH_LOGIN_PER_IP_PER_DAY", "1000")
    )
    AUTH_LOGIN_PER_EMAIL_PER_MINUTE = int(
        os.getenv("AUTH_LOGIN_PER_EMAIL_PER_MINUTE", "10")
    )
    AUTH_LOGIN_PER_EMAIL_PER_DAY = int(
        os.getenv("AUTH_LOGIN_PER_EMAIL_PER_DAY", "100")
    )
    AUTH_REGISTER_PER_IP_PER_MINUTE = int(
        os.getenv("AUTH_REGISTER_PER_IP_PER_MINUTE", "20")
    )
    AUTH_REGISTER_PER_IP_PER_DAY = int(
        os.getenv("AUTH_REGISTER_PER_IP_PER_DAY", "200")
    )
    AUTH_REGISTER_PER_EMAIL_PER_MINUTE = int(
        os.getenv("AUTH_REGISTER_PER_EMAIL_PER_MINUTE", "5")
    )
    AUTH_REGISTER_PER_EMAIL_PER_DAY = int(
        os.getenv("AUTH_REGISTER_PER_EMAIL_PER_DAY", "20")
    )
    # P2-6: password (or email) confirmation tries of DELETE /auth/me, per user.
    AUTH_DELETE_PER_USER_PER_MINUTE = int(
        os.getenv("AUTH_DELETE_PER_USER_PER_MINUTE", "5")
    )
    AUTH_DELETE_PER_USER_PER_DAY = int(
        os.getenv("AUTH_DELETE_PER_USER_PER_DAY", "20")
    )

    # Retention marking is opt-in.
    RETENTION_MARKING_ENABLED = os.getenv(
        "RETENTION_MARKING_ENABLED", "false"
    ).strip().lower() == "true"

    # Background job configuration
    JOB_MAX_ATTEMPTS = int(
        os.getenv("JOB_MAX_ATTEMPTS", "3")
    )

    JOB_TIMEOUT_SECONDS = int(
        os.getenv("JOB_TIMEOUT_SECONDS", "300")
    )

    DESIGN_JOB_TIMEOUT_SECONDS = int(
        os.getenv("DESIGN_JOB_TIMEOUT_SECONDS", "900")
    )

    BENCHMARK_JOB_TIMEOUT_SECONDS = int(
        os.getenv("BENCHMARK_JOB_TIMEOUT_SECONDS", "1800")
    )

    if BENCHMARK_JOB_TIMEOUT_SECONDS <= 0:
        raise ValueError(
            "BENCHMARK_JOB_TIMEOUT_SECONDS must be positive."
        )

    JOB_RETRY_DELAY_SECONDS = int(
        os.getenv("JOB_RETRY_DELAY_SECONDS", "10")
    )

    JOB_RETRY_MAX_DELAY_SECONDS = int(
        os.getenv("JOB_RETRY_MAX_DELAY_SECONDS", "30")
    )

    JOB_POLL_INTERVAL_SECONDS = float(
        os.getenv("JOB_POLL_INTERVAL_SECONDS", "3")
    )


settings = Settings()
settings.validate_storage_settings()
