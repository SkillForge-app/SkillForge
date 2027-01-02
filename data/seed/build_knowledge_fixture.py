"""Build `knowledge_passages.json` once, from AI's reviewed fixture passages, with AI's real embedding model.

Not part of the pipeline and not needed to load the rows: `python -m skillforge_data.seed_knowledge` only reads the
JSON this writes. Run it again only when `ai/tests/fixtures/knowledge/passages.yaml` changes, or when AI's embedding
version changes. From data/, with AI's package installed (docs/ai-install.md) and the pinned model available
(SKILLFORGE_MODEL_CACHE):

    python seed/build_knowledge_fixture.py

Each page of the passages becomes one document. Its HTML is built here from the page's own title and our summaries
(never the page's text): the passages are summaries in our own words (the YAML's header), so that is what is stored.
Each passage becomes one chunk, with its own chunk_id, and is embedded as a document (no query prefix), the way the
pipeline embeds chunks. Every passage is screened with AI's injection rules (`screen_text`); a finding that is an
error stops the build. The licence is AI's host rule (`licence_for_url`), stored as DE stores a crawl list's label.
"""
from __future__ import annotations

import hashlib
import html
import json
from collections import defaultdict
from datetime import UTC, datetime, time
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from skillforge_data.adapters import ai
from skillforge_data.pipeline.config import EMBEDDING_MODEL
from skillforge_data.seed_knowledge import DEFAULT_FIXTURE, PIPELINE_VERSION

REPO = Path(__file__).resolve().parents[2]
PASSAGES = REPO / "ai" / "tests" / "fixtures" / "knowledge" / "passages.yaml"
ERRORS = frozenset({"override", "role_marker", "multilingual", "secret", "exfiltration"})   # as AI's check_spec


def source_sha256() -> str:
    """sha256 of passages.yaml with LF line ends (a Windows checkout has CRLF): tests/test_seed_knowledge.py compares it."""
    return hashlib.sha256(PASSAGES.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def page_html(title: str, texts: list[str]) -> str:
    body = "\n".join(f"<p>{html.escape(text)}</p>" for text in texts)
    return (f'<!doctype html>\n<html lang="en">\n<head><meta charset="utf-8"><title>{html.escape(title)}</title></head>\n'
            f"<body>\n<main>\n<h1>{html.escape(title)}</h1>\n{body}\n</main>\n</body>\n</html>\n")


def main() -> None:
    from core.knowledge import licence_for_url, screen_text
    from core.knowledge.injection_guard import ScreeningReport

    if ai.embedding_version_from_ai() != ai.EMBEDDING_VERSION:
        raise SystemExit("AI's embedding model is not the pinned one: update adapters/ai.py first")
    source = yaml.safe_load(PASSAGES.read_text(encoding="utf-8"))
    config = ai.default_extract_config()
    embed = ai.make_embed()

    by_url: dict[str, list[dict]] = defaultdict(list)
    for passage in source["passages"]:
        by_url[ai.normalise_url(passage["source_url"])].append(passage)

    pages = []
    for url, passages in by_url.items():
        titles = {p["title"] for p in passages}
        if len(titles) != 1:
            raise SystemExit(f"{url}: its passages give {len(titles)} titles")
        title = titles.pop()
        texts = [p["text"].strip() for p in passages]
        text = "\n\n".join(texts)
        findings = screen_text(text, source_hosts=[urlsplit(url).hostname or ""])
        if any(f.category in ERRORS for f in findings):
            raise SystemExit(f"{url}: AI's injection rules flag its passages: {[f.code for f in findings]}")
        spdx = licence_for_url(url)
        vectors = embed(texts)
        retrieved = min(str(p["retrieved"]) for p in passages)
        pages.append({
            "url": url, "title": title, "html": page_html(title, texts), "text": text, "language": "en",
            "screening": ScreeningReport(findings=findings).model_dump(mode="json"),
            "fetched_at": datetime.combine(datetime.fromisoformat(retrieved).date(), time(), UTC).isoformat(),
            "domains": sorted({p["domain"] for p in passages}),
            "license": spdx or "unknown", "license_source": "manual" if spdx else "unknown",
            "chunks": [
                {"chunk_id": p["chunk_id"], "text": t, "position": i, "word_count": len(t.split()),
                 "content_hash": hashlib.sha256(t.encode("utf-8")).hexdigest(), "section": [], "concepts": [],
                 "embedding": [float(x) for x in vector]}
                for i, (p, t, vector) in enumerate(zip(passages, texts, vectors, strict=True))
            ],
        })
    fixture = {
        "about": ("AI's reviewed fixture passages (ai/tests/fixtures/knowledge/passages.yaml): summaries in our own words of "
                  "real pages, one chunk each. Built by data/seed/build_knowledge_fixture.py; loaded by "
                  "python -m skillforge_data.seed_knowledge."),
        "source": "ai/tests/fixtures/knowledge/passages.yaml",
        "source_version": source["version"],
        "source_sha256": source_sha256(),
        "pipeline_version": PIPELINE_VERSION,
        "extract_fingerprint": config.fingerprint(),
        "chunking": {"target_words": config.chunking.target_words, "overlap_words": config.chunking.overlap_words},
        "embedding_model": EMBEDDING_MODEL,
        "embedding_version": ai.EMBEDDING_VERSION,
        "pages": pages,
    }
    DEFAULT_FIXTURE.write_text(json.dumps(fixture, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"{DEFAULT_FIXTURE.name}: {len(pages)} pages, {sum(len(p['chunks']) for p in pages)} chunks")


if __name__ == "__main__":
    main()
