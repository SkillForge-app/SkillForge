import pytest

from backend.app.core.load_test_safety import (
    UnsafeLoadTestEnvironment,
    fake_ai_enabled,
    require_fake_ai,
)


@pytest.fixture
def fake_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("SKILLFORGE_PIPELINE", "fake")
    monkeypatch.setenv("SKILLFORGE_LLM_BACKEND", "fake")


def test_fake_environment_accepted(fake_environment):
    assert fake_ai_enabled()
    require_fake_ai()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("APP_ENV", "production"),
        ("APP_ENV", "development"),
        ("SKILLFORGE_PIPELINE", "real"),
        ("SKILLFORGE_LLM_BACKEND", "real"),
        ("SKILLFORGE_PIPELINE", ""),
        ("SKILLFORGE_LLM_BACKEND", ""),
    ],
)
def test_unsafe_environment_rejected(
    fake_environment, monkeypatch, key, value
):
    monkeypatch.setenv(key, value)

    assert not fake_ai_enabled()

    with pytest.raises(UnsafeLoadTestEnvironment):
        require_fake_ai()


@pytest.mark.parametrize(
    "key",
    [
        "APP_ENV",
        "SKILLFORGE_PIPELINE",
        "SKILLFORGE_LLM_BACKEND",
    ],
)
def test_missing_configuration_rejected(
    fake_environment, monkeypatch, key
):
    monkeypatch.delenv(key)

    with pytest.raises(UnsafeLoadTestEnvironment):
        require_fake_ai()


def test_load_metadata_disabled(monkeypatch):
    from backend.app.core.load_test_safety import load_test_metadata

    monkeypatch.delenv("SKILLFORGE_LOAD_TEST", raising=False)

    assert load_test_metadata() == {}


def test_load_metadata_fake(fake_environment, monkeypatch):
    from backend.app.core.load_test_safety import load_test_metadata

    monkeypatch.setenv("SKILLFORGE_LOAD_TEST", "1")

    assert load_test_metadata() == {"load_test": True}


def test_load_metadata_real_rejected(fake_environment, monkeypatch):
    from backend.app.core.load_test_safety import load_test_metadata

    monkeypatch.setenv("SKILLFORGE_LOAD_TEST", "1")
    monkeypatch.setenv("SKILLFORGE_PIPELINE", "real")

    with pytest.raises(UnsafeLoadTestEnvironment):
        load_test_metadata()
