"""Demo rows for `knowledge.knowledge_chunks`, for integration work. **Not for production.**

    python -m skillforge_data.seed_demo                     # dry run: says what would happen, writes nothing
    python -m skillforge_data.seed_demo --apply             # load the demo rows
    python -m skillforge_data.seed_demo --remove            # dry run of the removal
    python -m skillforge_data.seed_demo --remove --apply    # remove the demo rows, and only them

Twenty chunks about non-disclosure agreements (domain `legal/contracts`) on the made-up host `demo.skillforge.invalid`. The text was
written for this demo. The chunks and their vectors come from `data/seed/legal_contracts_demo.json`, built once with AI's real
extraction and embedding model (`data/seed/build_fixture.py`), so loading them needs no model and no network. The rows are written by
the pipeline's own `process_document()`.

Exit code: 0 done (or dry run), 1 an error, 2 refused (nothing was written). The connection comes from `DATABASE_URL`.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import psycopg

from .adapters.ai import EMBEDDING_VERSION
from .interfaces import ExtractedChunk, ExtractedPage
from .pipeline.config import EMBEDDING_MODEL, PipelineConfig
from .pipeline.process import RawPage, process_document

logger = logging.getLogger("skillforge_data.seed_demo")

DEMO_HOST = "demo.skillforge.invalid"          # .invalid never resolves (RFC 2606)
DEMO_DOMAIN = "legal/contracts"
DEFAULT_FIXTURE = Path(__file__).resolve().parents[1] / "seed" / "legal_contracts_demo.json"
CONNECT_TIMEOUT = 10


class SeedRefused(Exception):
    """Nothing was written."""


@dataclass(frozen=True)
class _Chunking:
    target_words: int
    overlap_words: int


@dataclass(frozen=True)
class _ExtractConfig:
    """What `PipelineConfig` reads from AI's `ExtractConfig`, as it was when the fixture was built."""

    chunking: _Chunking
    value: str

    def fingerprint(self) -> str:
        return self.value


def load_fixture(path: Path) -> dict:
    """Read the fixture and refuse one that is not what this code expects."""
    fixture = json.loads(Path(path).read_text(encoding="utf-8"))
    if (fixture["embedding_model"], fixture["embedding_version"]) != (EMBEDDING_MODEL, EMBEDDING_VERSION):
        raise SeedRefused("the fixture's embedding_model or embedding_version is not the pinned one: "
                          "build it again (data/seed/build_fixture.py)")
    if any(urlsplit(page["url"]).hostname != DEMO_HOST for page in fixture["pages"]):
        raise SeedRefused(f"every page of the fixture must be on {DEMO_HOST}: --remove finds the demo rows by this host")
    return fixture


def pipeline_config(fixture: dict) -> PipelineConfig:
    return PipelineConfig(
        pipeline_version=fixture["pipeline_version"], embedding_version=fixture["embedding_version"],
        extract_config=_ExtractConfig(_Chunking(**fixture["chunking"]), fixture["extract_fingerprint"]),
    )


def _check_active(conn: psycopg.Connection, config: PipelineConfig) -> None:
    """The views show one chunk config and one embedding version. Rows of any other would be stored and never seen."""
    row = conn.execute("SELECT chunk_config_hash, embedding_version FROM knowledge.active_config").fetchone()
    if row is None:
        return                                  # an empty database: the pipeline creates the row with the demo's values
    if row[1] != config.embedding_version:
        raise SeedRefused("the active embedding_version of this database is not the fixture's")
    if row[0] != config.chunk_config_hash():
        raise SeedRefused("the active chunk config of this database is not the demo's, so the demo rows would be invisible. "
                          "The demo goes into a database without crawled data")


def seed(conn: psycopg.Connection, fixture: dict) -> dict[str, int]:
    """Write every page of the fixture with `process_document()`, all or nothing. Running it again changes nothing."""
    config = pipeline_config(fixture)
    pages = {page["url"]: page for page in fixture["pages"]}
    vectors = {c["text"]: c["embedding"] for page in fixture["pages"] for c in page["chunks"]}

    def extract(content: bytes | str, *, url: str, retrieved) -> ExtractedPage:
        page = pages[url]
        chunks = tuple(
            ExtractedChunk(chunk_id=c["chunk_id"], text=c["text"], position=c["position"], word_count=c["word_count"],
                           content_hash=c["content_hash"], section=tuple(c["section"]), concepts=tuple(c["concepts"]))
            for c in page["chunks"]
        )
        return ExtractedPage(url=url, title=page["title"], text=page["text"], quality_ok=True, language=page["language"],
                             screening=page["screening"], chunks=chunks)

    counts = {"pages_written": 0, "pages_unchanged": 0}
    with conn.transaction():
        _check_active(conn, config)
        for url, page in pages.items():
            result = process_document(
                conn,
                RawPage(url=url, content=page["html"].encode("utf-8"), fetched_at=datetime.fromisoformat(fixture["fetched_at"]),
                        domains=(fixture["domain"],), content_type="text/html", license=fixture["license"], license_source="manual"),
                config=config, extract=extract, embed=lambda texts: [vectors[text] for text in texts],
                normalise_url=lambda value: value,           # the fixture holds canonical URLs
            )
            if result.status not in ("processed", "unchanged"):
                raise SeedRefused(f"{url}: {result.status}: {result.error}")
            counts["pages_written" if result.status == "processed" else "pages_unchanged"] += 1
        counts["chunks_visible"] = conn.execute(
            "SELECT count(*) FROM knowledge.knowledge_chunks WHERE source_url = ANY(%s)", (list(pages),)).fetchone()[0]
    return counts


def remove(conn: psycopg.Connection) -> dict[str, int]:
    """Delete the sources of the demo host (documents, chunks, embeddings and domains go with them by cascade).

    The `active_config` row goes too when it is the demo's and no chunk of that config is left: the demo created it.
    """
    with conn.transaction():
        hashes = [row[0] for row in conn.execute(
            "SELECT DISTINCT c.chunk_config_hash FROM knowledge.chunks c JOIN knowledge.documents d ON d.id = c.document_id "
            "JOIN knowledge.sources s ON s.id = d.source_id WHERE s.host = %s", (DEMO_HOST,)).fetchall()]
        chunks = conn.execute(
            "SELECT count(*) FROM knowledge.chunks c JOIN knowledge.documents d ON d.id = c.document_id "
            "JOIN knowledge.sources s ON s.id = d.source_id WHERE s.host = %s", (DEMO_HOST,)).fetchone()[0]
        sources = conn.execute("DELETE FROM knowledge.sources WHERE host = %s", (DEMO_HOST,)).rowcount
        active = conn.execute(
            "DELETE FROM knowledge.active_config a WHERE a.chunk_config_hash = ANY(%s) "
            "AND NOT EXISTS (SELECT 1 FROM knowledge.chunks c WHERE c.chunk_config_hash = a.chunk_config_hash)", (hashes,)).rowcount
    return {"sources_removed": sources, "chunks_removed": chunks, "active_config_removed": active}


def main(argv: Sequence[str] | None = None, *, conn: psycopg.Connection | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m skillforge_data.seed_demo",
        description="Demo rows for knowledge_chunks. Not for production. Without --apply nothing is written.")
    parser.add_argument("--apply", action="store_true", help="really write or delete; without it the run is a dry run")
    parser.add_argument("--remove", action="store_true", help="remove the demo rows instead of loading them")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    own = conn is None
    if own:
        url = os.environ.get("DATABASE_URL", "").replace("postgresql+psycopg://", "postgresql://")
        if not url:
            logger.error("DATABASE_URL is not set; nothing was run")
            return 1
        try:
            conn = psycopg.connect(url, autocommit=True, connect_timeout=CONNECT_TIMEOUT)
        except psycopg.Error as exc:           # the text of the error can quote the connection string
            logger.error("cannot connect to the database (%s)", type(exc).__name__)
            return 1
    action = "remove" if args.remove else "seed"
    try:
        fixture = None if args.remove else load_fixture(DEFAULT_FIXTURE)
        with conn.transaction(force_rollback=not args.apply):
            counts = remove(conn) if args.remove else seed(conn, fixture)
    except SeedRefused as exc:
        logger.error("refused, nothing was written: %s", exc)
        return 2
    finally:
        if own:
            conn.close()
    if not args.apply:
        logger.info("DRY RUN: nothing was written. The counts are what --apply would do now.")
    logger.info(json.dumps({"event": "seed_demo", "action": action, "applied": args.apply, **counts}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
