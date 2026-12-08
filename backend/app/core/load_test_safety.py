import os


class UnsafeLoadTestEnvironment(RuntimeError):
    """Load testing requires fake AI execution."""


def fake_ai_enabled() -> bool:
    return (
        os.getenv("APP_ENV") == "test"
        and os.getenv("SKILLFORGE_PIPELINE") == "fake"
        and os.getenv("SKILLFORGE_LLM_BACKEND") == "fake"
    )


def require_fake_ai() -> None:
    if not fake_ai_enabled():
        raise UnsafeLoadTestEnvironment(
            "Load testing requires test environment and fake AI."
        )


def load_test_enabled() -> bool:
    return os.getenv("SKILLFORGE_LOAD_TEST") == "1"


def load_test_metadata() -> dict[str, bool]:
    if not load_test_enabled():
        return {}

    require_fake_ai()
    return {"load_test": True}
