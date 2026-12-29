"""DE-10: the loader of AI's benchmark releases checks the sha256 the way AI does, and refuses anything else. No network."""
import hashlib
import json
from pathlib import Path

import pytest

from skillforge_data.datasets import DatasetError, compute_dataset_sha256, load_release

REAL = Path(__file__).resolve().parents[2] / "ai" / "evaluation" / "benchmarks" / "seed" / "releases" / "1.0.0"
REAL_SHA256 = "67bb9b8cb14183181ce8a80a260626e3006a5508a22e5a7523cb464b46b8b605"

FILES = {
    "README.md": b"# tiny\n",
    "prompts.jsonl": b'{"id": "a/p1", "text": "one"}\n{"id": "a/p2", "text": "two"}\n',
    "schemas/prompts.schema.json": b'{"type": "object"}\n',
}


def make_release(folder: Path, files=FILES, **override) -> Path:
    for name, body in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(body)
    hashes = {n: hashlib.sha256(b).hexdigest() for n, b in files.items()}
    manifest = {"dataset": "tiny", "version": "1.0.0", "created": "2026-11-16", "counts": {"prompts": 2},
                "files": hashes, "dataset_sha256": compute_dataset_sha256(hashes)}
    manifest.update(override)
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return folder


def test_a_matching_release_loads_with_its_records(tmp_path):
    loaded = load_release(make_release(tmp_path))
    assert (loaded.name, loaded.version) == ("tiny", "1.0.0")
    assert [r["id"] for r in loaded.records["prompts.jsonl"]] == ["a/p1", "a/p2"]
    assert loaded.counts == {"prompts": 2} and set(loaded.file_hashes) == set(FILES)


def test_loading_twice_gives_equal_results(tmp_path):
    make_release(tmp_path)
    assert load_release(tmp_path) == load_release(tmp_path)


def test_dataset_sha256_hashes_sorted_path_digest_lines():
    hashes = {"b.txt": "b" * 64, "a.txt": "a" * 64}
    text = f"a.txt:{'a' * 64}\nb.txt:{'b' * 64}\n"
    assert compute_dataset_sha256(hashes) == hashlib.sha256(text.encode()).hexdigest()


def test_a_changed_file_is_refused(tmp_path):
    make_release(tmp_path)
    (tmp_path / "prompts.jsonl").write_bytes(b'{"id": "a/p1", "text": "edited"}\n')
    with pytest.raises(DatasetError, match=r"prompts\.jsonl: sha256 differs"):
        load_release(tmp_path)


def test_a_missing_file_is_refused(tmp_path):
    make_release(tmp_path)
    (tmp_path / "README.md").unlink()
    with pytest.raises(DatasetError, match=r"README\.md.*missing"):
        load_release(tmp_path)


def test_a_file_that_is_not_in_the_manifest_is_refused(tmp_path):
    make_release(tmp_path)
    (tmp_path / "extra.jsonl").write_text("{}\n")
    with pytest.raises(DatasetError, match="not listed"):
        load_release(tmp_path)


def test_a_wrong_dataset_sha256_is_refused(tmp_path):
    make_release(tmp_path, dataset_sha256="0" * 64)
    with pytest.raises(DatasetError, match="does not match the listed files"):
        load_release(tmp_path)


def test_a_digest_changed_in_the_manifest_is_refused(tmp_path):
    make_release(tmp_path)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    manifest["files"]["README.md"] = "f" * 64
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(DatasetError):
        load_release(tmp_path)


def test_an_expected_sha256_that_differs_is_refused(tmp_path):
    make_release(tmp_path)
    with pytest.raises(DatasetError, match="not the expected"):
        load_release(tmp_path, expected_sha256="1" * 64)


@pytest.mark.parametrize("name", ["../x.txt", "/etc/passwd", "a\\b.txt", "./a.txt", "manifest.json"])
def test_unsafe_file_names_in_the_manifest_are_refused(tmp_path, name):
    make_release(tmp_path)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    manifest["files"][name] = "a" * 64
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(DatasetError, match="unsafe"):
        load_release(tmp_path)


def test_a_missing_manifest_or_folder_is_refused(tmp_path):
    with pytest.raises(DatasetError, match="manifest.json is missing"):
        load_release(tmp_path)
    with pytest.raises(DatasetError, match="not found"):
        load_release(tmp_path / "nope")


def test_a_bad_json_line_is_refused(tmp_path):
    make_release(tmp_path, {"bad.jsonl": b"{not json}\n"})
    with pytest.raises(DatasetError, match=r"bad\.jsonl:1"):
        load_release(tmp_path)


def test_the_real_seed_benchmark_1_0_0_loads_and_has_ais_sha256():
    assert REAL.is_dir(), f"AI's release is not in the repository at {REAL}: the test must not pass without it"
    loaded = load_release(REAL, expected_sha256=REAL_SHA256)
    assert (loaded.name, loaded.version, loaded.dataset_sha256) == ("skillforge-seed-benchmark", "1.0.0", REAL_SHA256)
    assert {k: len(v) for k, v in loaded.records.items()} == {
        "skills.jsonl": 10, "prompts.jsonl": 140, "rubrics.jsonl": 62, "requests.jsonl": 30}
    assert loaded.counts["labelled_requests"] == 30 and len(loaded.file_hashes) == 9
