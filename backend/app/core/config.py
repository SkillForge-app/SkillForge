import os
from pathlib import Path

from backend.app.core.production_config import (
    validate_production_configuration,
)


validate_production_configuration()



class Settings:
    APP_NAME = os.getenv("APP_NAME", "AgentForge Backend")
    APP_VERSION = os.getenv("APP_VERSION", "0.1.0")
    DEBUG = os.getenv("DEBUG", "false").lower() == "true"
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
