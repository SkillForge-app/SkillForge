"""Build the demo fixture once, with AI's real extract_page() and AI's real embedding model.

Not part of the pipeline and not needed to load the demo: `python -m skillforge_data.seed_demo` only reads the JSON this writes.
Run it again only when the pages here change, or when AI's extraction or embedding version changes. From data/, with AI's package
installed (docs/ai-install.md) and the pinned model available (SKILLFORGE_MODEL_CACHE):

    python seed/build_fixture.py
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from skillforge_data.adapters import ai
from skillforge_data.pipeline.config import EMBEDDING_MODEL
from skillforge_data.seed_demo import DEMO_DOMAIN, DEMO_HOST

SEED = Path(__file__).resolve().parent
OUTPUT = SEED / "legal_contracts_demo.json"
PAGES = ("nda-information", "nda-term-and-enforcement")
PIPELINE_VERSION = "demo-seed-1"          # its own chunk config, so demo chunks are never mixed up with crawled ones
FETCHED_AT = datetime(2026, 12, 8, tzinfo=UTC)


def main() -> None:
    if ai.embedding_version_from_ai() != ai.EMBEDDING_VERSION:
        raise SystemExit("AI's embedding model is not the pinned one: update adapters/ai.py first")
    config = ai.default_extract_config()
    extract, embed = ai.make_extract(config), ai.make_embed()
    pages = []
    for name in PAGES:
        url = ai.normalise_url(f"https://{DEMO_HOST}/legal/contracts/{name}")
        html = (SEED / "pages" / f"{name}.html").read_text(encoding="utf-8")
        page = extract(html.encode("utf-8"), url=url, retrieved=FETCHED_AT.date())
        if not page.quality_ok:
            raise SystemExit(f"{name}: AI's extraction rejected the page: {page.quality_reasons} {page.screening}")
        vectors = embed([chunk.text for chunk in page.chunks])
        pages.append({
            "url": url, "html": html, "title": page.title, "text": page.text, "language": page.language,
            "screening": page.screening,
            "chunks": [
                {"chunk_id": c.chunk_id, "text": c.text, "position": c.position, "word_count": c.word_count,
                 "content_hash": c.content_hash, "section": list(c.section), "concepts": list(c.concepts), "embedding": vector}
                for c, vector in zip(page.chunks, vectors, strict=True)
            ],
        })
    fixture = {
        "about": "DEMO DATA, not for production. Text written for SkillForge; built by data/seed/build_fixture.py.",
        "domain": DEMO_DOMAIN,
        "license": "CC0-1.0",
        "fetched_at": FETCHED_AT.isoformat(),
        "pipeline_version": PIPELINE_VERSION,
        "extract_fingerprint": config.fingerprint(),
        "chunking": {"target_words": config.chunking.target_words, "overlap_words": config.chunking.overlap_words},
        "embedding_model": EMBEDDING_MODEL,
        "embedding_version": ai.EMBEDDING_VERSION,
        "pages": pages,
    }
    OUTPUT.write_text(json.dumps(fixture, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"{OUTPUT.name}: {len(pages)} pages, {sum(len(p['chunks']) for p in pages)} chunks")


if __name__ == "__main__":
    main()
