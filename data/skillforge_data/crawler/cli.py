"""DE-04: run one crawl from the command line (what `compose.scraping.yaml`'s `crawler` service runs).

    python -m skillforge_data.crawler --urls FILE --domain DOMAIN [--domain DOMAIN ...] --pipeline-version VERSION [--skill-domain DOMAIN]

`FILE` has one URL per line; a line may be `URL<TAB>label` (a licence label of AI's `crawl_list()`, see `licensing.WEB_LICENCE_LABELS`).
Blank lines and lines starting with `#` are ignored. It does what `Crawler.run()` does: every URL is fetched politely, robots.txt and the
list of removed URLs are respected, and the run is written to `crawl_runs` (and `sources`). **It hands no page to the pipeline**: nothing
is extracted, embedded or stored beyond that (no `on_page`), because the image has no AI code.

Settings, all from the environment, nothing invented:
  DATABASE_URL           the database (as in `daily.py`)
  SKILLFORGE_DENY_LIST   the file of removed URLs. Without a readable one the crawl stops (takedown.load_removed_urls)
  HTTP_PROXY / HTTPS_PROXY / NO_PROXY   read by httpx: the way out (compose.scraping.yaml sets them)
The fetch settings are `FetchConfig()`'s defaults.

One JSON line per step in the log (`event: crawl.step`): read_urls, normalise, connect (when no connection is given), crawl.
Exit code 0: the run ended `succeeded` or `partial`. 1: a step failed, or every page failed (`failed`).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import psycopg

from ..interfaces import NormaliseUrl
from .fetcher import FetchConfig, HttpFetcher, PageFetcher
from .run import Crawler, CrawlItem

logger = logging.getLogger("skillforge.data.crawl")
CONNECT_TIMEOUT = 10


def _step(name: str, work: Callable[[], Any]) -> tuple[bool, Any]:
    """Run one step and write its one JSON line. Never raises. Returns (ok, what the step returned)."""
    started, clock = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), time.monotonic()
    value: Any = None
    try:
        value = work()
        # What a step returns for the next one (keys that start with "_") is never written: it can hold the URLs or the connection.
        fields = {k: v for k, v in value.items() if not k.startswith("_")} if isinstance(value, dict) else {}
        ok = fields.pop("ok", True)
    except Exception as exc:  # noqa: BLE001 - written in the step's line and in the exit code
        fields, ok = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}, False
    line = {"event": "crawl.step", "step": name, "ok": ok, "started_at": started, "seconds": round(time.monotonic() - clock, 3), **fields}
    logger.log(logging.INFO if ok else logging.ERROR, json.dumps(line, sort_keys=True, default=str))
    return ok, value


def read_urls(path: str | Path) -> list[CrawlItem]:
    items: list[CrawlItem] = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        url, _, label = line.partition("\t")
        items.append((url.strip(), label.strip() or None) if label.strip() else url.strip())
    return items


def _normalise(given: NormaliseUrl | None) -> NormaliseUrl:
    if given is not None:
        return given
    from ..adapters import (
        ai as adapter,  # AI's `normalise_url`: the image of the crawler may not have it
    )
    normalise = adapter.make_normalise_url()
    normalise("https://example.invalid/")         # fail here, with the reason, and not at the first URL
    return normalise


def _connect() -> psycopg.Connection:
    url = os.environ.get("DATABASE_URL", "").replace("postgresql+psycopg://", "postgresql://")
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    try:
        return psycopg.connect(url, autocommit=True, connect_timeout=CONNECT_TIMEOUT)
    except psycopg.Error as exc:                 # the text of the error can quote the connection string, so only its type is kept
        raise RuntimeError(f"cannot connect to the database ({type(exc).__name__})") from None


def main(argv: Sequence[str] | None = None, *, conn: psycopg.Connection | None = None, fetcher: PageFetcher | None = None,
         normalise_url: NormaliseUrl | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m skillforge_data.crawler", description="Run one crawl.")
    parser.add_argument("--urls", required=True, help="a file with one URL per line (URL<TAB>label for a licence label)")
    parser.add_argument("--domain", action="append", required=True, help="a skill domain of the pages; repeat for more")
    parser.add_argument("--pipeline-version", required=True, help="the version of the fetch/clean code, kept in crawl_runs")
    parser.add_argument("--skill-domain", help="the domain the run was started for, kept in crawl_runs")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    ok, urls = _step("read_urls", lambda: {"urls": len(items := read_urls(args.urls)), "_items": items})
    if not ok:
        return 1
    items = urls["_items"]
    ok, normalise = _step("normalise", lambda: {"_fn": _normalise(normalise_url)})
    if not ok:
        return 1
    normalise = normalise["_fn"]
    own = conn is None
    if own:
        ok, opened = _step("connect", lambda: {"_conn": _connect()})
        if not ok:
            return 1
        conn = opened["_conn"]
    config = FetchConfig()
    page_fetcher = fetcher or HttpFetcher(config)

    def crawl() -> dict[str, Any]:
        summary = Crawler(conn, page_fetcher, normalise, config=config, pipeline_version=args.pipeline_version).run(
            items, domains=args.domain, skill_domain=args.skill_domain)
        return {"ok": summary.status != "failed", "status": summary.status, "run_id": str(summary.run_id), "fetched": summary.fetched,
                "unchanged": summary.unchanged, "blocked": summary.blocked, "failed": summary.failed, "duplicates": summary.duplicates,
                "errors": [e[:200] for e in summary.errors[-3:]]}

    try:
        ok, _ = _step("crawl", crawl)
    finally:
        if fetcher is None and hasattr(page_fetcher, "close"):
            page_fetcher.close()
        if own and conn is not None:
            conn.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
