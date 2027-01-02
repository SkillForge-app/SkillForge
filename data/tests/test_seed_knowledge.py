"""The starter knowledge base (skillforge_data/seed_knowledge.py): AI's 71 fixture passages as knowledge_chunks rows.
No model and no network: the vectors are in the committed fixture."""
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

import pytest
from fakes import T0, FakeEmbed, FakeExtract, fake_normalise_url, page_bytes

from skillforge_data import seed_demo, seed_knowledge
from skillforge_data.adapters.ai import EMBEDDING_VERSION
from skillforge_data.pipeline.process import RawPage, process_document

ROLES = Path(__file__).resolve().parents[1] / "db" / "roles-local.sql"
PASSAGES = Path(__file__).resolve().parents[2] / "ai" / "tests" / "fixtures" / "knowledge" / "passages.yaml"
TABLES = ("sources", "source_domains", "documents", "chunks", "embeddings", "active_config", "crawl_runs")
CHUNKS, PAGES = 71, 31


def fixture_file():
    return json.loads(seed_knowledge.DEFAULT_FIXTURE.read_text(encoding="utf-8"))


def all_chunks(fixture):
    return [chunk for page in fixture["pages"] for chunk in page["chunks"]]


def snapshot(conn):
    return {t: sorted(str(row) for row in conn.execute(f"SELECT * FROM knowledge.{t}").fetchall()) for t in TABLES}


def as_ai_reader(conn, sql, *params):
    """One query as the role AI uses, with the grants of db/roles-local.sql (all rolled back with the test)."""
    conn.execute(ROLES.read_text(encoding="utf-8"))
    conn.execute("SET LOCAL ROLE skillforge_ai_reader")
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.execute("RESET ROLE")


def write(tmp_path, fixture):
    path = tmp_path / "other.json"
    path.write_text(json.dumps(fixture), encoding="utf-8")
    return path


# ------------------------------------------------------------------------------------------- the fixture file
def test_the_fixture_is_the_71_passages_with_unit_vectors_of_the_pinned_model():
    fixture = fixture_file()
    chunks = all_chunks(fixture)
    assert len(fixture["pages"]) == PAGES and len(chunks) == CHUNKS
    assert len({c["chunk_id"] for c in chunks}) == CHUNKS and len({page["url"] for page in fixture["pages"]}) == PAGES
    assert (fixture["embedding_model"], fixture["embedding_version"]) == ("local/BAAI/bge-small-en-v1.5", EMBEDDING_VERSION)
    assert fixture["pipeline_version"] == seed_knowledge.PIPELINE_VERSION
    for chunk in chunks:
        assert len(chunk["embedding"]) == 384 and abs(math.sqrt(sum(x * x for x in chunk["embedding"])) - 1) < 0.001
        assert chunk["content_hash"] == hashlib.sha256(chunk["text"].encode("utf-8")).hexdigest()
    assert len({tuple(c["embedding"]) for c in chunks}) == CHUNKS, "every chunk has its own vector"
    for page in fixture["pages"]:
        assert page["screening"]["findings"] == [] and not page["screening"]["rejected"]
        assert [c["position"] for c in page["chunks"]] == list(range(len(page["chunks"])))


def test_the_fixture_is_current_with_ais_passages():
    """If AI changes passages.yaml, build the fixture again (data/seed/build_knowledge_fixture.py)."""
    current = hashlib.sha256(PASSAGES.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    assert fixture_file()["source_sha256"] == current, "passages.yaml changed: run data/seed/build_knowledge_fixture.py"


def test_a_fixture_of_another_embedding_version_is_refused(tmp_path):
    path = write(tmp_path, {**fixture_file(), "embedding_version": "another/model@0#x:sha256=0"})
    with pytest.raises(seed_knowledge.SeedRefused, match="embedding_version"):
        seed_knowledge.load_fixture(path)


def test_a_fixture_of_another_pipeline_version_is_refused(tmp_path):
    path = write(tmp_path, {**fixture_file(), "pipeline_version": "crawl-1"})
    with pytest.raises(seed_knowledge.SeedRefused, match="pipeline_version"):
        seed_knowledge.load_fixture(path)


def test_a_fixture_with_a_page_twice_is_refused(tmp_path):
    fixture = fixture_file()
    fixture["pages"].append(fixture["pages"][0])
    with pytest.raises(seed_knowledge.SeedRefused, match="twice"):
        seed_knowledge.load_fixture(write(tmp_path, fixture))


# ------------------------------------------------------------------------------------------------- apply
def test_after_apply_the_ai_reader_sees_the_71_rows_searches_them_and_filters_by_domain(db):
    assert seed_knowledge.main(["--apply"], conn=db) == 0

    rows = as_ai_reader(db, "SELECT chunk_id, source_url, title, text, domains, embedding_model FROM knowledge.knowledge_chunks")
    assert len(rows) == CHUNKS
    assert all(title and text and domains and model == "local/BAAI/bge-small-en-v1.5"
               for _, _, title, text, domains, model in rows)

    fixture = fixture_file()
    one = fixture["pages"][3]["chunks"][0]
    nearest = as_ai_reader(
        db, "SELECT chunk_id, 1 - (embedding <=> %s::public.vector) FROM knowledge.knowledge_chunks "
            "ORDER BY embedding <=> %s::public.vector LIMIT 1", str(one["embedding"]), str(one["embedding"]))
    assert nearest[0][0] == one["chunk_id"] and nearest[0][1] == pytest.approx(1.0, abs=1e-4)

    per_domain = Counter(domain for page in fixture["pages"] for domain in page["domains"] for _ in page["chunks"])
    assert len(per_domain) == 10
    for domain, count in per_domain.items():
        found = as_ai_reader(db, "SELECT chunk_id FROM knowledge.knowledge_chunks WHERE domains && %s::text[]", [domain])
        assert len(found) == count, domain


def test_a_dry_run_is_the_default_and_writes_nothing(db, caplog):
    before = snapshot(db)
    caplog.set_level("INFO")
    assert seed_knowledge.main([], conn=db) == 0
    assert snapshot(db) == before
    assert "DRY RUN" in caplog.text and f'"chunks_visible": {CHUNKS}' in caplog.text


def test_applying_twice_changes_nothing(db):
    seed_knowledge.main(["--apply"], conn=db)
    first = snapshot(db)
    assert seed_knowledge.main(["--apply"], conn=db) == 0
    assert snapshot(db) == first and len(first["chunks"]) == CHUNKS


def test_if_empty_loads_an_empty_base_and_skips_one_that_shows_chunks(db, caplog):
    caplog.set_level("INFO")
    assert seed_knowledge.main(["--apply", "--if-empty"], conn=db) == 0
    first = snapshot(db)
    assert len(first["chunks"]) == CHUNKS

    assert seed_knowledge.main(["--apply", "--if-empty"], conn=db) == 0
    assert snapshot(db) == first
    assert '"action": "skip"' in caplog.text and f'"chunks_visible": {CHUNKS}' in caplog.text


def test_if_empty_skips_a_base_with_crawled_chunks(db, caplog):
    """A deployment whose knowledge base a crawl filled keeps exactly that: the seed writes nothing."""
    demo =seed_demo.pipeline_config(seed_demo.load_fixture(seed_demo.DEFAULT_FIXTURE))
    page = RawPage(url="https://docs.example.org/guide", content=page_bytes(("alpha one", "alpha two")), fetched_at=T0,
                   domains=("legal/contracts",), content_type="text/html")
    assert process_document(db, page, config=demo, extract=FakeExtract(), embed=FakeEmbed(),
                            normalise_url=fake_normalise_url).status == "processed"
    before = snapshot(db)
    caplog.set_level("INFO")
    assert seed_knowledge.main(["--apply", "--if-empty"], conn=db) == 0
    assert snapshot(db) == before and '"action": "skip"' in caplog.text


def test_if_empty_does_not_go_with_remove(capsys):
    with pytest.raises(SystemExit) as stopped:
        seed_knowledge.main(["--remove", "--if-empty"])
    assert stopped.value.code == 2 and "--if-empty" in capsys.readouterr().err


# ------------------------------------------------------------------------------------------------- remove
def test_remove_gives_back_the_database_as_it_was(db):
    before = snapshot(db)
    seed_knowledge.main(["--apply"], conn=db)
    seeded = snapshot(db)
    assert len(seeded["chunks"]) == CHUNKS and len(seeded["sources"]) == PAGES and len(seeded["active_config"]) == 1

    assert seed_knowledge.main(["--remove"], conn=db) == 0, "without --apply it only counts"
    assert snapshot(db) == seeded

    assert seed_knowledge.main(["--remove", "--apply"], conn=db) == 0
    assert snapshot(db) == before


def test_remove_keeps_a_page_that_was_also_crawled(db):
    seed_knowledge.main(["--apply"], conn=db)
    fixture = fixture_file()
    url = fixture["pages"][0]["url"]
    # The same URL, fetched later by another pipeline version (a crawl): its source must stay.
    config = seed_knowledge.pipeline_config({**fixture, "pipeline_version": "crawl-1"})
    page = RawPage(url=url, content=page_bytes(("alpha one", "alpha two")), fetched_at=T0, domains=("legal/contracts",),
                   content_type="text/html")
    assert process_document(db, page, config=config, extract=FakeExtract(), embed=FakeEmbed(),
                            normalise_url=fake_normalise_url).status == "processed"

    assert seed_knowledge.main(["--remove", "--apply"], conn=db) == 0

    sources = [row[0] for row in db.execute("SELECT url FROM knowledge.sources").fetchall()]
    assert sources == [url]
    assert db.execute("SELECT count(*) FROM knowledge.documents").fetchone()[0] == 2, "every document of it stays"


# ------------------------------------------------------------------------------------------------ refusals
def test_it_refuses_when_the_active_config_is_another_one(db, caplog):
    seed_demo.main(["--apply"], conn=db)      # another chunk config is active: the rows would never be seen
    before = snapshot(db)
    assert seed_knowledge.main(["--apply"], conn=db) == 2
    assert snapshot(db) == before and "chunk config" in caplog.text


def test_without_database_url_nothing_is_run(monkeypatch, caplog):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert seed_knowledge.main(["--apply"]) == 1
    assert "DATABASE_URL" in caplog.text
