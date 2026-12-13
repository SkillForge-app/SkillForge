import pytest

from backend.app.compiler.claude_artifacts import _truncate


@pytest.mark.parametrize(
    ("text", "limit", "expected"),
    [
        ("Short text", 200, "Short text"),
        ("Alpha beta gamma", 11, "Alpha beta\u2026"),
        ("Alpha beta gamma", 9, "Alpha\u2026"),
        ("abcdefghijk", 5, "\u2026"),
        ("Alpha", 1, "\u2026"),
        ("Alpha", 0, ""),
        ("", 200, ""),
        ("Alpha beta", 10, "Alpha beta"),
    ],
)
def test_description_truncation(
    text: str,
    limit: int,
    expected: str,
) -> None:
    result = _truncate(text, limit)

    assert result == expected
    assert len(result) <= limit


def test_long_description_preserves_complete_words() -> None:
    text = "Generate reliable Python applications " * 20

    result = _truncate(text, 200)

    assert len(result) <= 200
    assert result.endswith("\u2026")
    assert result[:-1].split() == text.split()[
        :len(result[:-1].split())
    ]


@pytest.mark.parametrize(
    ("text", "limit", "expected"),
    [
        ("Alpha beta gamma", 12, "Alpha beta\u2026"),
        ("Alpha beta gamma", 13, "Alpha beta\u2026"),
        ("Alpha beta gamma", 7, "Alpha\u2026"),
    ],
)
def test_truncation_at_whitespace_boundary(
    text: str,
    limit: int,
    expected: str,
) -> None:
    result = _truncate(text, limit)
    assert result == expected
    assert len(result) <= limit
