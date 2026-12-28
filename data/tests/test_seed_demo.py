"""The demo rows of knowledge_chunks (skillforge_data/seed_demo.py). No model and no network: the vectors are in the fixture."""
import hashlib
import json
import math
from pathlib import Path

import pytest
from fakes import (
    T0,
    FakeEmbed,
    FakeExtract,
    fake_normalise_url,
    page_bytes,
)

from skillforge_data import seed_demo
from skillforge_data.adapters.ai import EMBEDDING_VERSION
from skillforge_data.pipeline.process import RawPage, process_document

ROLES = Path(__file__).resolve().parents[1] / "db" / "roles-local.sql"
TABLES = ("sources", "source_domains", "documents", "chunks", "embeddings", "active_config", "crawl_runs")
VIEW_COLUMNS = ["chunk_id", "source_url", "title", "retrieved", "text", "section", "concepts", "content_hash", "domains",
                "embedding_model", "embedding"]
COUNT = 20


def fixture_file():
    return json.loads(seed_demo.DEFAULT_FIXTURE.read_text(encoding="utf-8"))


def snapshot(conn):
    return {t: sorted(str(row) for row in conn.execute(f"SELECT * FROM knowledge.{t}").fetchall()) for t in TABLES}


def as_ai_reader(conn, sql, *params):
    """Run one query as the role AI uses, with the grants of db/roles-local.sql (all rolled back with the test)."""
    conn.execute(ROLES.read_text(encoding="utf-8"))
    conn.execute("SET LOCAL ROLE skillforge_ai_reader")
    try:
        cursor = conn.execute(sql, params)
        return [c.name for c in cursor.description], cursor.fetchall()
    finally:
        conn.execute("RESET ROLE")


# ------------------------------------------------------------------------------------------- the fixture file
def test_the_fixture_is_twenty_chunks_of_one_domain_with_unit_vectors_of_the_pinned_model():
    fixture = fixture_file()
    chunks = [chunk for page in fixture["pages"] for chunk in page["chunks"]]
    assert len(chunks) == COUNT and len({c["chunk_id"] for c in chunks}) == COUNT
    assert (fixture["domain"], fixture["license"]) == ("legal/contracts", "CC0-1.0")
    assert (fixture["embedding_model"], fixture["embedding_version"]) == ("local/BAAI/bge-small-en-v1.5", EMBEDDING_VERSION)
    assert all(page["url"].startswith("https://demo.skillforge.invalid/") for page in fixture["pages"])
    for chunk in chunks:
        assert len(chunk["embedding"]) == 384 and abs(math.sqrt(sum(x * x for x in chunk["embedding"])) - 1) < 0.001
        assert chunk["content_hash"] == hashlib.sha256(chunk["text"].encode("utf-8")).hexdigest()
    assert len({tuple(c["embedding"]) for c in chunks}) == COUNT, "every chunk has its own vector"


def test_a_fixture_of_another_embedding_version_is_refused(tmp_path):
    other = {**fixture_file(), "embedding_version": "another/model@0#x:sha256=0"}
    path = tmp_path / "other.json"
    path.write_text(json.dumps(other), encoding="utf-8")
    with pytest.raises(seed_demo.SeedRefused, match="embedding_version"):
        seed_demo.load_fixture(path)


def test_a_fixture_with_a_page_on_another_host_is_refused(tmp_path):
    other = fixture_file()
    other["pages"][0]["url"] = "https://example.org/real-page"
    path = tmp_path / "other.json"
    path.write_text(json.dumps(other), encoding="utf-8")
    with pytest.raises(seed_demo.SeedRefused, match="demo.skillforge.invalid"):
        seed_demo.load_fixture(path)


# ------------------------------------------------------------------------------------------------- apply
def test_after_apply_the_ai_reader_sees_the_twenty_rows_searches_them_and_filters_by_domain(db):
    assert seed_demo.main(["--apply"], conn=db) == 0

    columns, rows = as_ai_reader(db, "SELECT * FROM knowledge.knowledge_chunks")
    assert columns == VIEW_COLUMNS and len(rows) == COUNT
    for row in rows:
        values = dict(zip(columns, row, strict=True))
        assert values["source_url"].startswith("https://demo.skillforge.invalid/")
        assert values["title"] and values["text"] and values["domains"] == ["legal/contracts"]
        assert values["embedding_model"] == "local/BAAI/bge-small-en-v1.5"

    one = fixture_file()["pages"][1]["chunks"][3]
    _, nearest = as_ai_reader(
        db, "SELECT chunk_id, 1 - (embedding <=> %s::public.vector) FROM knowledge.knowledge_chunks "
            "ORDER BY embedding <=> %s::public.vector LIMIT 1", str(one["embedding"]), str(one["embedding"]))
    assert nearest[0][0] == one["chunk_id"] and nearest[0][1] == pytest.approx(1.0, abs=1e-4)

    _, filtered = as_ai_reader(db, "SELECT chunk_id FROM knowledge.knowledge_chunks WHERE domains && %s::text[]", ["legal/contracts"])
    assert len(filtered) == COUNT
    _, other = as_ai_reader(db, "SELECT chunk_id FROM knowledge.knowledge_chunks WHERE domains && %s::text[]", ["technology/ai"])
    assert other == []


def test_a_dry_run_is_the_default_and_writes_nothing(db, caplog):
    before = snapshot(db)
    caplog.set_level("INFO")
    assert seed_demo.main([], conn=db) == 0
    assert snapshot(db) == before
    assert "DRY RUN" in caplog.text and '"chunks_visible": 20' in caplog.text


def test_applying_twice_changes_nothing(db):
    seed_demo.main(["--apply"], conn=db)
    first = snapshot(db)
    assert seed_demo.main(["--apply"], conn=db) == 0
    assert snapshot(db) == first and len(first["chunks"]) == COUNT


# ------------------------------------------------------------------------------------------------- remove
def test_remove_gives_back_the_database_as_it_was(db):
    before = snapshot(db)
    seed_demo.main(["--apply"], conn=db)
    seeded = snapshot(db)
    assert len(seeded["chunks"]) == COUNT and len(seeded["active_config"]) == 1

    assert seed_demo.main(["--remove"], conn=db) == 0, "without --apply it only counts"
    assert snapshot(db) == seeded

    assert seed_demo.main(["--remove", "--apply"], conn=db) == 0
    assert snapshot(db) == before


def test_remove_leaves_every_other_row(db):
    seed_demo.main(["--apply"], conn=db)
    config = seed_demo.pipeline_config(seed_demo.load_fixture(seed_demo.DEFAULT_FIXTURE))   # the config that is active now
    page = RawPage(url="https://docs.example.org/guide", content=page_bytes(("alpha one", "alpha two")), fetched_at=T0,
                   domains=("legal/contracts",), content_type="text/html")
    assert process_document(db, page, config=config, extract=FakeExtract(), embed=FakeEmbed(),
                            normalise_url=fake_normalise_url).status == "processed"
    seeded = snapshot(db)
    assert len(seeded["sources"]) == 3

    assert seed_demo.main(["--remove", "--apply"], conn=db) == 0

    urls = [r[0] for r in db.execute("SELECT source_url FROM knowledge.knowledge_chunks").fetchall()]
    assert urls == ["https://docs.example.org/guide"] * 2, "the other page is still stored and still visible"
    after = snapshot(db)
    assert after["active_config"] == seeded["active_config"], "another page still needs it"
    assert all(set(after[t]) <= set(seeded[t]) for t in TABLES), "no row was changed"
    assert [len(after[t]) for t in ("sources", "documents", "chunks", "embeddings", "source_domains")] == [1, 1, 2, 2, 1]


# ------------------------------------------------------------------------------------------------ refusals
@pytest.mark.parametrize(
    ("chunk_config_hash", "embedding_version", "says"),
    [(None, "another-version", "embedding_version"), ("0" * 64, EMBEDDING_VERSION, "chunk config")],
    ids=["another embedding version", "another chunk config"],
)
def test_it_refuses_when_the_database_shows_something_else(db, caplog, chunk_config_hash, embedding_version, says):
    fixture = seed_demo.load_fixture(seed_demo.DEFAULT_FIXTURE)
    db.execute("INSERT INTO knowledge.active_config (chunk_config_hash, embedding_version) VALUES (%s, %s)",
               (chunk_config_hash or seed_demo.pipeline_config(fixture).chunk_config_hash(), embedding_version))
    before = snapshot(db)
    assert seed_demo.main(["--apply"], conn=db) == 2
    assert snapshot(db) == before and says in caplog.text


def test_without_database_url_nothing_is_run(monkeypatch, caplog):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert seed_demo.main(["--apply"]) == 1
    assert "DATABASE_URL" in caplog.text
