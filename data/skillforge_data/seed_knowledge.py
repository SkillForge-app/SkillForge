"""The starter knowledge base: AI's 71 reviewed fixture passages as rows of `knowledge.knowledge_chunks`.

    python -m skillforge_data.seed_knowledge                          # dry run: says what would happen, writes nothing
    python -m skillforge_data.seed_knowledge --apply                  # load the rows (running it again changes nothing)
    python -m skillforge_data.seed_knowledge --apply --if-empty       # load them only if the view shows no chunk at all
    python -m skillforge_data.seed_knowledge --remove [--apply]       # remove these rows, and only them

What it loads: `data/seed/knowledge_passages.json`, built once by `data/seed/build_knowledge_fixture.py` from AI's
`ai/tests/fixtures/knowledge/passages.yaml` (version 1.1.0): 71 passages over the 10 seed domains, from 31 real pages.
Every passage is a summary in our own words of a page whose URL and title were checked on its `retrieved` date, with a
human spot-check (the file's header). One page = one source and one document; one passage = one chunk, its vector
made by AI's pinned embedding model, so loading needs no model and no network. The rows are written by the pipeline's
own `process_document()`, with the pipeline version `ai-fixture-passages-1`: its own chunk config, never mixed up
with crawled chunks.

Until a crawl fills the knowledge base, these are the passages the Skill Architect can cite on a real-mode
deployment. `devops/deploy/deploy.sh` runs `--apply --if-empty` after each real-mode deploy.

The view shows one chunk config at a time (`knowledge.active_config`): it refuses to load into a database whose
active config is another one (crawled data), since the rows would be stored and never seen.

Exit code: 0 done (or dry run, or nothing to do), 1 an error, 2 refused (nothing was written). The connection comes
from `DATABASE_URL` (the owner role: the AI reader role is read-only).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import psycopg

from .adapters.ai import EMBEDDING_VERSION
from .interfaces import ExtractedChunk, ExtractedPage
from .pipeline.config import EMBEDDING_MODEL, PipelineConfig
from .pipeline.process import RawPage, process_document
from .seed_demo import SeedRefused, _check_active, pipeline_config

logger = logging.getLogger("skillforge_data.seed_knowledge")

PIPELINE_VERSION = "ai-fixture-passages-1"
DEFAULT_FIXTURE = Path(__file__).resolve().parents[1] / "seed" / "knowledge_passages.json"
CONNECT_TIMEOUT = 10


def load_fixture(path: Path = DEFAULT_FIXTURE) -> dict:
    """Read the fixture and refuse one that is not what this code expects."""
    fixture = json.loads(Path(path).read_text(encoding="utf-8"))
    if (fixture["embedding_model"], fixture["embedding_version"]) != (EMBEDDING_MODEL, EMBEDDING_VERSION):
        raise SeedRefused("the fixture's embedding_model or embedding_version is not the pinned one: "
                          "build it again (data/seed/build_knowledge_fixture.py)")
    if fixture["pipeline_version"] != PIPELINE_VERSION:
        raise SeedRefused(f"the fixture's pipeline_version is not {PIPELINE_VERSION}: --remove finds its rows by it")
    urls = [page["url"] for page in fixture["pages"]]
    if len(set(urls)) != len(urls):
        raise SeedRefused("a page is listed twice in the fixture")
    return fixture


def visible_chunks(conn: psycopg.Connection) -> int:
    return conn.execute("SELECT count(*) FROM knowledge.knowledge_chunks").fetchone()[0]


def seed(conn: psycopg.Connection, fixture: dict) -> dict[str, int]:
    """Write every page of the fixture with `process_document()`, all or nothing. Running it again changes nothing."""
    config: PipelineConfig = pipeline_config(fixture)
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
                RawPage(url=url, content=page["html"].encode("utf-8"), fetched_at=datetime.fromisoformat(page["fetched_at"]),
                        domains=tuple(page["domains"]), content_type="text/html", license=page["license"],
                        license_source=page["license_source"]),
                config=config, extract=extract, embed=lambda texts: [vectors[text] for text in texts],
                normalise_url=lambda value: value,           # the fixture holds canonical URLs (AI's normalise_url)
            )
            if result.status not in ("processed", "unchanged"):
                raise SeedRefused(f"{url}: {result.status}: {result.error}")
            counts["pages_written" if result.status == "processed" else "pages_unchanged"] += 1
        counts["chunks_visible"] = conn.execute(
            "SELECT count(*) FROM knowledge.knowledge_chunks WHERE source_url = ANY(%s)", (list(pages),)).fetchone()[0]
    return counts


def remove(conn: psycopg.Connection, fixture: dict) -> dict[str, int]:
    """Delete the fixture's sources that hold only documents of this pipeline version (their documents, chunks,
    embeddings and domains go with them by cascade). A page that was also crawled keeps its source and every row.

    The `active_config` row goes too when it is this seed's and no chunk of that config is left: the seed created it.
    """
    urls = [page["url"] for page in fixture["pages"]]
    ours = ("s.url = ANY(%s) AND NOT EXISTS (SELECT 1 FROM knowledge.documents o "
            "WHERE o.source_id = s.id AND o.pipeline_version <> %s)")
    with conn.transaction():
        hashes = [row[0] for row in conn.execute(
            "SELECT DISTINCT c.chunk_config_hash FROM knowledge.chunks c JOIN knowledge.documents d ON d.id = c.document_id "
            f"JOIN knowledge.sources s ON s.id = d.source_id WHERE {ours}", (urls, PIPELINE_VERSION)).fetchall()]
        chunks = conn.execute(
            "SELECT count(*) FROM knowledge.chunks c JOIN knowledge.documents d ON d.id = c.document_id "
            f"JOIN knowledge.sources s ON s.id = d.source_id WHERE {ours}", (urls, PIPELINE_VERSION)).fetchone()[0]
        sources = conn.execute(f"DELETE FROM knowledge.sources s WHERE {ours}", (urls, PIPELINE_VERSION)).rowcount
        active = conn.execute(
            "DELETE FROM knowledge.active_config a WHERE a.chunk_config_hash = ANY(%s) "
            "AND NOT EXISTS (SELECT 1 FROM knowledge.chunks c WHERE c.chunk_config_hash = a.chunk_config_hash)", (hashes,)).rowcount
    return {"sources_removed": sources, "chunks_removed": chunks, "active_config_removed": active}


def main(argv: Sequence[str] | None = None, *, conn: psycopg.Connection | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m skillforge_data.seed_knowledge",
        description="AI's reviewed fixture passages as knowledge_chunks rows. Without --apply nothing is written.")
    parser.add_argument("--apply", action="store_true", help="really write or delete; without it the run is a dry run")
    parser.add_argument("--remove", action="store_true", help="remove these rows instead of loading them")
    parser.add_argument("--if-empty", action="store_true",
                        help="load only when knowledge_chunks shows no chunk at all (what deploy.sh runs)")
    args = parser.parse_args(argv)
    if args.remove and args.if_empty:
        parser.error("--if-empty goes with loading, not with --remove")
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
        fixture = load_fixture(DEFAULT_FIXTURE)
        if args.if_empty and (existing := visible_chunks(conn)):
            logger.info(json.dumps({"event": "seed_knowledge", "action": "skip", "applied": False,
                                    "chunks_visible": existing}, sort_keys=True))
            return 0
        with conn.transaction(force_rollback=not args.apply):
            counts = remove(conn, fixture) if args.remove else seed(conn, fixture)
    except SeedRefused as exc:
        logger.error("refused, nothing was written: %s", exc)
        return 2
    except psycopg.Error as exc:
        logger.error("database error, nothing was written (%s)", type(exc).__name__)
        return 1
    finally:
        if own:
            conn.close()
    if not args.apply:
        logger.info("DRY RUN: nothing was written. The counts are what --apply would do now.")
    logger.info(json.dumps({"event": "seed_knowledge", "action": action, "applied": args.apply, **counts}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
