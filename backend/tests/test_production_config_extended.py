import pytest

from backend.app.core.production_config import (
    ProductionConfigurationError,
    validate_production_configuration,
)


@pytest.fixture
def production_env():
    return {
        "APP_ENV": "production",
        "DEBUG": "false",
        "DATABASE_URL": (
            "postgresql+psycopg://user:password@db/skillforge"
        ),
        "REDIS_URL": "redis://redis:6379/0",
        "PUBLIC_BASE_URL": "https://example.com",
        "JWT_SECRET_KEY": "a" * 48,
        "SESSION_SECRET_KEY": "b" * 48,
    }


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("PUBLIC_BASE_URL", "https://example.com:invalid"),
        ("PUBLIC_BASE_URL", "https://example.com:65536"),
        ("PUBLIC_BASE_URL", "https://example.com:0"),
        ("PUBLIC_BASE_URL", "https://example.com "),
        ("DATABASE_URL", "postgresql+invalid://db/skillforge"),
        ("DATABASE_URL", "postgresql+psycopg://db:0/skillforge"),
        ("REDIS_URL", "redis://redis:0/0"),
        ("REDIS_URL", "redis://redis:6379/invalid"),
        ("REDIS_URL", "redis://redis:6379/-1"),
        ("REDIS_URL", "redis://redis:6379/0#fragment"),
        ("JWT_SECRET_KEY", " " * 48),
        ("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "0"),
        ("JOB_MAX_ATTEMPTS", "-1"),
        ("JOB_TIMEOUT_SECONDS", "invalid"),
        ("DESIGN_JOB_TIMEOUT_SECONDS", "0"),
        ("JOB_RETRY_DELAY_SECONDS", "-10"),
        ("JOB_RETRY_MAX_DELAY_SECONDS", "1"),
        ("JOB_POLL_INTERVAL_SECONDS", "nan"),
        ("JOB_POLL_INTERVAL_SECONDS", "inf"),
        ("JOB_POLL_INTERVAL_SECONDS", "0"),
    ],
)
def test_invalid_configuration(
    production_env,
    name,
    value,
):
    production_env[name] = value

    with pytest.raises(ProductionConfigurationError):
        validate_production_configuration(production_env)


def test_valid_custom_job_configuration(production_env):
    production_env.update({
        "JOB_MAX_ATTEMPTS": "5",
        "JOB_TIMEOUT_SECONDS": "600",
        "JOB_RETRY_DELAY_SECONDS": "15",
        "JOB_RETRY_MAX_DELAY_SECONDS": "60",
        "JOB_POLL_INTERVAL_SECONDS": "0.5",
    })

    validate_production_configuration(production_env)


def test_valid_tls_redis(production_env):
    production_env["REDIS_URL"] = "rediss://redis:6380/1"

    validate_production_configuration(production_env)
