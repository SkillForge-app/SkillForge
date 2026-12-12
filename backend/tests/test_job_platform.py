import pytest

from backend.app.core.job_platform import classify_platform


@pytest.mark.parametrize(
    ("targets", "expected"),
    [
        ("claude_code", "claude_code"),
        ("claude", "claude_code"),
        ("codex", "codex"),
        (["claude"], "claude_code"),
        (["codex"], "codex"),
        (["claude", "codex"], "multi"),
        (["claude_code", "claude"], "claude_code"),
        (["codex", "codex"], "codex"),
        ([], "unknown"),
        (None, "unknown"),
        ("invalid", "unknown"),
        (["codex", "invalid"], "unknown"),
        (" CODEX ", "codex"),
    ],
)
def test_platform_classification(targets, expected):
    assert classify_platform(targets) == expected
