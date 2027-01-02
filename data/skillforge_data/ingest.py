"""DE-04 + DE-05: crawl a list of URLs AND process every page with AI's real code (extract, chunk, embed, store).

    python -m skillforge_data.ingest --urls FILE --domain DOMAIN [--domain DOMAIN ...] --pipeline-version VERSION
                                     [--skill-domain DOMAIN] [--limit N]
    python -m skillforge_data.ingest --manifest FILE --pipeline-version VERSION [--skill-domain DOMAIN] [--limit N]

The options and the environment are those of `python -m skillforge_data.crawler` (`crawler/cli.py`): a file of URLs (`URL<TAB>label` allowed),
`DATABASE_URL`, and `SKILLFORGE_DENY_LIST` (without a readable list nothing is fetched and the command stops). The difference: every page that
is fetched is handed to `process_document()` with AI's real `extract_page` and `embed_sync` (`adapters/ai.py`), so the chunks and the embeddings
are stored. `--limit N` takes the first N URLs of the file only, to try the command on a few pages.

**`--manifest FILE`** (instead of `--urls` and `--domain`, which cannot be given with it): a TSV with one page per line, `URL<TAB>domain[<TAB>licence label]`;
blank lines and lines that start with `#` are ignored. The licence label is one of `licensing.WEB_LICENCE_LABELS` (a label that is not known means `unknown`).
The URLs are grouped by domain and **one crawl is run for each domain, with that domain as the pages' domain** (each crawl is its own row in `crawl_runs`; its
`skill_domain` is the domain, unless `--skill-domain` is given). **The whole manifest is checked before anything is fetched**: a line without a URL and a domain,
a URL that is not http(s), a domain that `knowledge.is_valid_domains()` would refuse (empty after trimming), or more than three columns: the command stops
with the line numbers and fetches nothing. With `--limit N` only the first N lines of the manifest are used. One JSON object at the end: the totals and `per_domain`.

What it needs (read from AI's code, 2 January 2027): **no LLM key and no network for AI's code**. `extract_page` is local (HTML cleaning, chunking,
the injection screen is rules, not a model). `embed_sync` with the role `embedding` runs the pinned local model `bge-small-en-v1.5` in-process;
the files must already be in `SKILLFORGE_MODEL_CACHE` (nothing is downloaded when `HF_HUB_OFFLINE=1`). The fetch itself needs the network.
No object storage is given, so the raw and clean text objects are not written (the database rows are).

At the end it prints **one JSON object on stdout** with the counts: pages fetched, unchanged, blocked (robots.txt or the deny-list), failed,
rejected (with the reasons), documents, chunks, embeddings, and the same per domain. The log lines (stderr) are one JSON line per step.
Exit code 0: the run ended `succeeded` or `partial`. 1: a step failed, or every page failed. 2: refused before anything was fetched (the database
already serves another chunk config or embedding version, so new rows would never be seen: the same rule as `seed_demo`).
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import uuid
from collections import Counter
from collections.abc import Sequence
from typing import Any

import psycopg

from .crawler.cli import _connect, _normalise, _step, read_urls
from .crawler.fetcher import FetchConfig, HttpFetcher, PageFetcher
from .crawler.run import Crawler, CrawlItem, CrawlSummary, _status
from .interfaces import Embed, ExtractConfigLike, ExtractPage, NormaliseUrl
from .pipeline.config import PipelineConfig
from .pipeline.process import ProcessResult, RawPage, process_document

logger = logging.getLogger("skillforge.data.crawl")


class Refused(Exception):
    """Nothing was fetched."""


def read_manifest(path: str, normalise: NormaliseUrl) -> list[tuple[str, str, str | None]]:
    """The lines of a manifest as (url, domain, licence label or None). Raises `Refused` with every bad line (the first 10), so nothing is fetched."""
    from pathlib import Path
    lines: list[tuple[str, str, str | None]] = []
    problems: list[str] = []
    for number, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip() or raw.strip().startswith("#"):
            continue
        columns = [column.strip() for column in raw.split("\t")]
        if len(columns) < 2 or len(columns) > 3:
            problems.append(f"line {number}: {len(columns)} column(s); a URL, a domain and, if known, a licence label are expected")
            continue
        url, domain, label = columns[0], columns[1], (columns[2] if len(columns) == 3 and columns[2] else None)
        if not domain:
            problems.append(f"line {number}: the domain is empty (knowledge.is_valid_domains() refuses a blank domain)")
            continue
        try:
            normalise(url)
        except ValueError:
            problems.append(f"line {number}: not an http(s) URL")
            continue
        lines.append((url, domain, label))
    if problems:
        raise Refused(f"the manifest has {len(problems)} bad line(s), nothing was fetched: " + "; ".join(problems[:10]))
    return lines


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def _real_ai(pipeline_version: str) -> tuple[ExtractPage, Embed, PipelineConfig]:
    """AI's real functions, through the adapter. Raises ImportError (with the install hint) when `skillforge` is not installed."""
    from .adapters import ai as adapter
    extract_config = adapter.default_extract_config()
    config = PipelineConfig(pipeline_version=pipeline_version, embedding_version=adapter.EMBEDDING_VERSION, extract_config=extract_config)
    return adapter.make_extract(extract_config), adapter.make_embed(), config


def _check_active(conn: psycopg.Connection, config: PipelineConfig) -> None:
    """The views show one chunk config and one embedding version (`knowledge.active_config`). Rows of any other would be stored and never seen."""
    row = conn.execute("SELECT chunk_config_hash, embedding_version FROM knowledge.active_config").fetchone()
    if row is None:
        return                                  # an empty database: the pipeline creates the row with these values
    if row[1] != config.embedding_version:
        raise Refused(f"the active embedding_version of this database is not {config.embedding_version}")
    if row[0] != config.chunk_config_hash():
        raise Refused("the active chunk config of this database is not the one of this pipeline version and AI's ExtractConfig: "
                      "the new rows would not be seen by the views")


def _counts(conn: psycopg.Connection, config: PipelineConfig, document_ids: list, domains: Sequence[str]) -> dict[str, Any]:
    """Documents, chunks and embeddings of the documents this command touched, for the active chunk config, in all and per domain."""
    chunk_hash = config.chunk_config_hash()
    chunks, embeddings = conn.execute(
        "SELECT count(DISTINCT c.id), count(e.chunk_id) FROM knowledge.chunks c LEFT JOIN knowledge.embeddings e ON e.chunk_id = c.id "
        "WHERE c.document_id = ANY(%s) AND c.chunk_config_hash = %s", (document_ids, chunk_hash)).fetchone()
    per_domain: dict[str, dict[str, int]] = {d: {"documents": 0, "chunks": 0, "embeddings": 0} for d in domains}
    for domain, documents in conn.execute(
            "SELECT sd.skill_domain, count(DISTINCT d.id) FROM knowledge.documents d JOIN knowledge.source_domains sd ON sd.source_id = d.source_id "
            "WHERE d.id = ANY(%s) GROUP BY 1", (document_ids,)).fetchall():
        per_domain.setdefault(domain, {"documents": 0, "chunks": 0, "embeddings": 0})["documents"] = documents
    for domain, domain_chunks in conn.execute(
            "SELECT d, count(DISTINCT c.id) FROM knowledge.chunks c JOIN knowledge.embeddings e ON e.chunk_id = c.id, unnest(e.domains) AS d "
            "WHERE c.document_id = ANY(%s) AND c.chunk_config_hash = %s GROUP BY 1", (document_ids, chunk_hash)).fetchall():
        entry = per_domain.setdefault(domain, {"documents": 0, "chunks": 0, "embeddings": 0})
        entry["chunks"] = entry["embeddings"] = domain_chunks      # one embedding per chunk
    return {"documents": len(document_ids), "chunks": chunks, "embeddings": embeddings, "per_domain": per_domain}


def main(argv: Sequence[str] | None = None, *, conn: psycopg.Connection | None = None, fetcher: PageFetcher | None = None,
         normalise_url: NormaliseUrl | None = None, extract: ExtractPage | None = None, embed: Embed | None = None,
         extract_config: ExtractConfigLike | None = None) -> int:
    """`extract`, `embed` and `extract_config` are given together by tests (fakes); without them AI's real code is used."""
    parser = argparse.ArgumentParser(prog="python -m skillforge_data.ingest", description="Crawl a list of URLs and process every page.")
    parser.add_argument("--urls", help="a file with one URL per line (URL<TAB>label for a licence label); with --domain")
    parser.add_argument("--domain", action="append", help="a skill domain of the pages; repeat for more; with --urls")
    parser.add_argument("--manifest", help="a TSV: URL<TAB>domain[<TAB>licence label]; one crawl per domain; instead of --urls and --domain")
    parser.add_argument("--pipeline-version", required=True, help="the version of the fetch/clean code, kept in crawl_runs and in chunk_config")
    parser.add_argument("--skill-domain", help="the domain the run was started for, kept in crawl_runs")
    parser.add_argument("--limit", type=_positive, help="only the first N URLs of the file (to try the command)")
    args = parser.parse_args(argv)
    if args.manifest and (args.urls or args.domain):
        parser.error("--manifest cannot be given with --urls or --domain: the manifest has the domain of each URL")
    if not args.manifest and not (args.urls and args.domain):
        parser.error("give --manifest, or --urls together with --domain")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    groups: list[tuple[list[str], list[CrawlItem], str | None]] = []       # (domains, items, skill_domain) of each crawl
    if args.manifest:
        ok, normalise = _step("normalise", lambda: {"_fn": _normalise(normalise_url)})
        if not ok:
            return 1
        normalise = normalise["_fn"]

        def manifest_step() -> dict[str, Any]:
            try:
                lines = read_manifest(args.manifest, normalise)
            except Refused as exc:
                return {"ok": False, "refused": str(exc)}
            lines = lines[: args.limit] if args.limit else lines
            by_domain: dict[str, list[CrawlItem]] = {}
            for url, domain, label in lines:
                by_domain.setdefault(domain, []).append((url, label) if label else url)
            groups.extend(([domain], found, args.skill_domain or domain) for domain, found in by_domain.items())
            return {"urls": len(lines), "domains": len(by_domain)}
        ok, _ = _step("read_manifest", manifest_step)
        if not ok:
            return 1
    else:
        ok, urls = _step("read_urls", lambda: {"urls": len(items := read_urls(args.urls)), "_items": items})
        if not ok:
            return 1
        items = urls["_items"][: args.limit] if args.limit else urls["_items"]
        ok, normalise = _step("normalise", lambda: {"_fn": _normalise(normalise_url)})
        if not ok:
            return 1
        normalise = normalise["_fn"]
        groups.append((list(args.domain), items, args.skill_domain))

    def build_ai() -> dict[str, Any]:
        if extract is not None and embed is not None and extract_config is not None:
            config = PipelineConfig(pipeline_version=args.pipeline_version, embedding_version="injected", extract_config=extract_config)
            return {"_ai": (extract, embed, config), "real": False}
        return {"_ai": _real_ai(args.pipeline_version), "real": True}
    ok, built = _step("ai", build_ai)
    if not ok:
        return 1
    page_extract, page_embed, config = built["_ai"]

    own = conn is None
    if own:
        ok, opened = _step("connect", lambda: {"_conn": _connect()})
        if not ok:
            return 1
        conn = opened["_conn"]
    fetch_config = FetchConfig()
    page_fetcher = fetcher or HttpFetcher(fetch_config)
    results: list[ProcessResult] = []
    report: dict[str, Any] = {}

    def check() -> dict[str, Any]:
        try:
            _check_active(conn, config)
        except Refused as exc:
            return {"ok": False, "refused": str(exc)}
        return {}

    def ingest() -> dict[str, Any]:
        def on_page(page: RawPage) -> ProcessResult:
            result = process_document(conn, page, config=config, extract=page_extract, embed=page_embed, normalise_url=normalise)
            results.append(result)
            return result

        crawler = Crawler(conn, page_fetcher, normalise, config=fetch_config, pipeline_version=args.pipeline_version)
        summaries = [crawler.run(items, domains=domains, on_page=on_page, skill_domain=skill_domain) for domains, items, skill_domain in groups]
        total = CrawlSummary(run_id=summaries[0].run_id if summaries else uuid.uuid4())
        for one in summaries:
            total.fetched += one.fetched
            total.unchanged += one.unchanged
            total.blocked += one.blocked
            total.failed += one.failed
            total.duplicates += one.duplicates
            total.errors += one.errors
        summary = total
        summary.status = _status(summary) if summaries else "succeeded"
        every_domain = list(dict.fromkeys(d for domains, _, _ in groups for d in domains))
        touched = list({r.document_id for r in results if r.document_id is not None})
        reasons: Counter[str] = Counter()
        for result in results:
            if result.status == "rejected":
                found = conn.execute("SELECT quality_reasons FROM knowledge.documents WHERE id = %s", (result.document_id,)).fetchone()
                reasons.update(found[0] if found and found[0] else ["no reason recorded"])
        by_status = Counter(r.status for r in results)
        report.update({
            "status": summary.status, "run_id": str(summary.run_id), "run_ids": [str(one.run_id) for one in summaries],
            "urls_given": sum(len(items) for _, items, _ in groups), "limit": args.limit,
            "pages_fetched": summary.fetched, "pages_processed": by_status["processed"], "pages_unchanged": summary.unchanged,
            "pages_blocked": summary.blocked, "pages_failed": summary.failed, "pages_duplicate": summary.duplicates,
            "pages_rejected": by_status["rejected"], "rejected_reasons": dict(sorted(reasons.items())),
            "errors": [e[:200] for e in summary.errors[-5:]],
            **_counts(conn, config, touched, every_domain),
        })
        return {"ok": summary.status != "failed", **{k: v for k, v in report.items() if k not in ("errors", "per_domain", "rejected_reasons")}}

    try:
        ok, _ = _step("check_active", check)
        if not ok:
            return 2
        ok, _ = _step("ingest", ingest)
    finally:
        if fetcher is None and hasattr(page_fetcher, "close"):
            page_fetcher.close()
        if own and conn is not None:
            conn.close()
    if report:
        print(json.dumps(report, sort_keys=True, default=str))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
