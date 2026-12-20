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
        "DATABASE_URL": "postgresql+psycopg://db/app",
        "REDIS_URL": "redis://redis:6379/0",
        "PUBLIC_BASE_URL": "https://skillforge.example.com",
        "JWT_SECRET_KEY": "a" * 48,
        "SESSION_SECRET_KEY": "b" * 48,
    }


def test_valid_production_configuration(production_env):
    validate_production_configuration(production_env)


def test_development_configuration():
    validate_production_configuration({})


def test_invalid_environment():
    with pytest.raises(ProductionConfigurationError):
        validate_production_configuration(
            {"APP_ENV": "prodution"}
        )


@pytest.mark.parametrize(
    "name",
    [
        "DATABASE_URL",
        "REDIS_URL",
        "PUBLIC_BASE_URL",
        "JWT_SECRET_KEY",
        "SESSION_SECRET_KEY",
    ],
)
def test_missing_required_setting(production_env, name):
    production_env.pop(name)

    with pytest.raises(
        ProductionConfigurationError,
        match=name,
    ):
        validate_production_configuration(production_env)


@pytest.mark.parametrize(
    "name,value",
    [
        ("DEBUG", "true"),
        ("JWT_SECRET_KEY", "short"),
        ("SESSION_SECRET_KEY", "short"),
        ("PUBLIC_BASE_URL", "http://example.com"),
        ("PUBLIC_BASE_URL", "https://user:pass@example.com"),
        ("PUBLIC_BASE_URL", "https://example.com?token=test"),
        ("PUBLIC_BASE_URL", "https://example.com/api"),
    ],
)
def test_invalid_production_setting(
    production_env, name, value
):
    production_env[name] = value

    with pytest.raises(ProductionConfigurationError):
        validate_production_configuration(production_env)


def test_shared_secrets_rejected(production_env):
    production_env["SESSION_SECRET_KEY"] = (
        production_env["JWT_SECRET_KEY"]
    )

    with pytest.raises(ProductionConfigurationError):
        validate_production_configuration(production_env)


def test_incomplete_oauth(production_env):
    production_env["GITHUB_CLIENT_ID"] = "test-id"

    with pytest.raises(
        ProductionConfigurationError,
        match="GITHUB",
    ):
        validate_production_configuration(production_env)


def test_staging_requires_secure_configuration(production_env):
    production_env["APP_ENV"] = "staging"
    production_env["DEBUG"] = "true"

    with pytest.raises(ProductionConfigurationError):
        validate_production_configuration(production_env)


def test_error_does_not_expose_secret(production_env):
    production_env["JWT_SECRET_KEY"] = "private-value"

    with pytest.raises(ProductionConfigurationError) as exc:
        validate_production_configuration(production_env)

    assert "private-value" not in str(exc.value)


@pytest.mark.parametrize(
    "name,value",
    [
        ("DATABASE_URL", "invalid-url"),
        ("DATABASE_URL", "sqlite:///test.db"),
        ("DATABASE_URL", "postgresql+psycopg://db"),
        ("REDIS_URL", "http://redis:6379"),
        ("REDIS_URL", "redis://"),
        ("REDIS_URL", "redis://redis:invalid"),
    ],
)
def test_invalid_service_urls(production_env, name, value):
    production_env[name] = value

    with pytest.raises(
        ProductionConfigurationError,
        match=name,
    ):
        validate_production_configuration(production_env)


def test_staging_preview_regex_allowed(production_env):
    production_env["APP_ENV"] = "staging"
    production_env["PREVIEW_ALLOWED_ORIGIN_REGEX"] = (
        r"^https://pr-[0-9]+\.preview\.example\.com$"
    )

    validate_production_configuration(production_env)


def test_invalid_staging_preview_regex_rejected(production_env):
    production_env["APP_ENV"] = "staging"
    production_env["PREVIEW_ALLOWED_ORIGIN_REGEX"] = "["

    with pytest.raises(
        ProductionConfigurationError,
        match="PREVIEW_ALLOWED_ORIGIN_REGEX",
    ):
        validate_production_configuration(production_env)


def test_production_preview_regex_rejected(production_env):
    production_env["PREVIEW_ALLOWED_ORIGIN_REGEX"] = (
        r"^https://preview\.example\.com$"
    )

    with pytest.raises(
        ProductionConfigurationError,
        match="PREVIEW_ALLOWED_ORIGIN_REGEX",
    ):
        validate_production_configuration(production_env)
