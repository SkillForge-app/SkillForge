import pytest

from backend.app.pipeline import evaluation_adapter as adapter


@pytest.fixture
def evaluation_root(monkeypatch, tmp_path):
    root = tmp_path / "evaluation"
    root.mkdir()

    monkeypatch.setattr(
        adapter,
        "evaluation_root",
        lambda: root,
    )

    return root


@pytest.mark.parametrize("version", ["1.0.0", "v1", "2.0.0-rc1"])
def test_valid_dataset_version(evaluation_root, version):
    expected = (
        evaluation_root
        / "benchmarks"
        / "seed"
        / "releases"
        / version
    ).resolve()

    assert adapter.resolve_release_dir(version) == expected


@pytest.mark.parametrize(
    "version",
    [
        "",
        ".",
        "..",
        "../private",
        "../../private",
        "/etc/passwd",
        "C:/Windows",
        "folder/version",
        "folder\\version",
        "version with spaces",
        "a" * 65,
        None,
        123,
    ],
)
def test_invalid_dataset_version(evaluation_root, version):
    with pytest.raises(ValueError, match="Invalid dataset version"):
        adapter.resolve_release_dir(version)


@pytest.mark.parametrize(
    "path",
    [
        "../private",
        "/etc",
        "C:/Windows",
        "custom-release",
        "",
    ],
)
def test_custom_release_path_rejected(evaluation_root, path):
    with pytest.raises(ValueError, match="Custom dataset"):
        adapter.resolve_release_dir("1.0.0", path)


def test_symlink_escape_rejected(evaluation_root, tmp_path):
    releases = (
        evaluation_root / "benchmarks" / "seed" / "releases"
    )
    releases.mkdir(parents=True)

    outside = tmp_path / "outside"
    outside.mkdir()

    try:
        (releases / "1.0.0").symlink_to(
            outside,
            target_is_directory=True,
        )
    except OSError:
        pytest.skip("Symlink creation unavailable")

    with pytest.raises(ValueError, match="Invalid dataset release path"):
        adapter.resolve_release_dir("1.0.0")
