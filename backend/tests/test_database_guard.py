import pytest

from backend.tests.database_guard import is_safe_test_database


@pytest.mark.parametrize(
    "name",
    [
        "skillforge_test",
        "skillforge_be05_test",
        "skillforge_be10_test",
    ],
)
def test_accepts_legacy_test_databases(name):
    assert is_safe_test_database(
        f"postgresql+psycopg://localhost/{name}"
    )


@pytest.mark.parametrize(
    "url",
    [
        "",
        "invalid-url",
        "sqlite:///skillforge_test",
        "postgresql://localhost/postgres",
        "postgresql://localhost/skillforge",
        "postgresql://localhost/skillforge_production",
        "postgresql://remote.example.com/skillforge_test",
        "postgresql://localhost/skillforge_be20_regression_invalid",
        "postgresql://localhost/skillforge_test_backup",
    ],
)
def test_rejects_unsafe_databases(url):
    assert not is_safe_test_database(url)


def test_accepts_explicit_regression_database(monkeypatch):
    name = "skillforge_be20_regression_123456789abc"

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("BE20_REGRESSION_DATABASE", name)

    assert is_safe_test_database(
        f"postgresql://localhost/{name}"
    )


def test_rejects_regression_without_test_environment(monkeypatch):
    name = "skillforge_be20_regression_123456789abc"

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("BE20_REGRESSION_DATABASE", name)

    assert not is_safe_test_database(
        f"postgresql://localhost/{name}"
    )


def test_rejects_unregistered_regression_database(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv(
        "BE20_REGRESSION_DATABASE",
        "skillforge_be20_regression_123456789abc",
    )

    assert not is_safe_test_database(
        "postgresql://localhost/skillforge_be20_regression_abcdef123456"
    )


@pytest.mark.parametrize("environment", ["production", "staging"])
def test_rejects_legacy_database_in_deployed_environment(
    monkeypatch, environment
):
    monkeypatch.setenv("APP_ENV", environment)

    assert not is_safe_test_database(
        "postgresql://localhost/skillforge_test"
    )


@pytest.mark.parametrize(
    "query",
    [
        "host=remote.example.com",
        "dbname=production",
        "service=production",
        "hostaddr=192.0.2.1",
    ],
)
def test_rejects_connection_overrides(query):
    assert not is_safe_test_database(
        f"postgresql://localhost/skillforge_test?{query}"
    )
