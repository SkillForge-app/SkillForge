"""kb-ingest's steps inside the one-off container (devops/aws/README.md, "Knowledge-base ingest").

files/kb-ingest-command.sh runs it in a container of the deployed worker image, as

    python /opt/kb-ingest/steps.py <dry-run|apply> <limit>

with the running release's data/ at /release/data (read-only, on PYTHONPATH), /release as the working directory,
DATABASE_URL for the skillforge_crawler role and SKILLFORGE_DENY_LIST from its env file. It runs Data Engineering's
two commands as fixed argument lists, never through a shell:

    python -m skillforge_data.seed_knowledge --remove [--apply]
    python -m skillforge_data.ingest --manifest data/seed/kb-sources.tsv --pipeline-version kb-2027-01 --limit N

Why the seed goes first: knowledge.active_config holds ONE chunk config, and the chunk config includes the pipeline
version. The starter seed's (ai-fixture-passages-1) is not the ingest's (kb-2027-01), so with the seed in place the
ingest refuses (exit 2), and crawled rows added after it would never be shown. The seed's --remove deletes only the
fixture's own sources (and its active_config row once no chunk of it is left). It never deletes a crawled row, and the
manifest must share no URL with the fixture (checked before anything runs). If an apply leaves no visible chunk at
all, the starter set is loaded again (--apply --if-empty, as deploy.sh does), so real mode never reads an empty base.

A dry run fetches nothing and writes nothing: the preflight below reads only, and the seed's own dry run deletes
inside a transaction it rolls back. DE's ingest has no dry run, so it runs on apply only.

stdout: only `kb-ingest: <key>=<integer or word>` lines (counts and timings); the host passes nothing else on.
stderr: the commands' own logs, which the host keeps in a private file. DE's JSON is read here and only its numbers
are printed: never page text, URLs or errors.

Exit: 0 the dry run passed, or the ingest ended succeeded or partial; 1 a step failed; 2 active_config is another
config (nothing removed or fetched); 3 refused before anything changed; 5 fewer crawled sources after than before.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

MANIFEST = "data/seed/kb-sources.tsv"
PIPELINE_VERSION = "kb-2027-01"
SEED_PIPELINE_VERSION = "ai-fixture-passages-1"
CONNECT_TIMEOUT = 10
# The numbers of DE's final JSON (ingest.py) that are printed. Anything else in it (run ids, errors, reasons,
# per_domain) stays out of the log.
INGEST_COUNTS = (
    "urls_given", "pages_fetched", "pages_processed", "pages_unchanged", "pages_blocked", "pages_failed",
    "pages_duplicate", "pages_rejected", "documents", "chunks", "embeddings",
)
INGEST_STATUSES = ("succeeded", "partial", "failed")
# The seed's own JSON log line for --remove (seed_knowledge.py): what it removed, or would remove.
SEED_REMOVE_COUNTS = ("sources_removed", "chunks_removed", "active_config_removed")


def out(key: str, value: object) -> None:
    print(f"kb-ingest: {key}={value}", flush=True)


def log(message: str) -> None:
    print(f"kb-ingest-steps: {message}", file=sys.stderr, flush=True)


def connect():
    import psycopg

    url = os.environ.get("DATABASE_URL", "").replace("postgresql+psycopg://", "postgresql://")
    if not url:
        log("DATABASE_URL is not set")
        return None
    try:
        return psycopg.connect(url, autocommit=True, connect_timeout=CONNECT_TIMEOUT)
    except psycopg.Error as exc:                 # the error's text can quote the connection string: its type only
        log(f"cannot connect to the database as the crawler role ({type(exc).__name__})")
        return None


def counts(conn) -> dict[str, int]:
    """Seed chunks, crawled sources and chunks (every other pipeline version), and what the view shows."""
    seed_chunks, crawl_sources, crawl_chunks = conn.execute(
        "SELECT count(DISTINCT c.id) FILTER (WHERE d.pipeline_version = %(seed)s), "
        "       count(DISTINCT d.source_id) FILTER (WHERE d.pipeline_version <> %(seed)s), "
        "       count(DISTINCT c.id) FILTER (WHERE d.pipeline_version <> %(seed)s) "
        "FROM knowledge.documents d LEFT JOIN knowledge.chunks c ON c.document_id = d.id",
        {"seed": SEED_PIPELINE_VERSION},
    ).fetchone()
    visible = conn.execute("SELECT count(*) FROM knowledge.knowledge_chunks").fetchone()[0]
    return {"seed_chunks": seed_chunks, "crawl_sources": crawl_sources, "crawl_chunks": crawl_chunks,
            "visible_chunks": visible}


def print_counts(found: dict[str, int], when: str) -> None:
    for key, value in found.items():
        out(f"{key}_{when}", value)


class Refused(Exception):
    """Nothing was changed."""


def preflight(conn, limit: int) -> str:
    """Reads only. Prints the manifest's numbers and returns the state of active_config: empty, seed, kb or other."""
    from skillforge_data.adapters import ai as adapter
    from skillforge_data.ingest import Refused as ManifestRefused
    from skillforge_data.ingest import read_manifest
    from skillforge_data.pipeline.config import PipelineConfig
    from skillforge_data.seed_demo import pipeline_config
    from skillforge_data.seed_knowledge import DEFAULT_FIXTURE, load_fixture
    from skillforge_data.takedown import DenyListError, load_removed_urls

    normalise = adapter.make_normalise_url()
    try:
        lines = read_manifest(MANIFEST, normalise)[:limit]
    except ManifestRefused as exc:
        raise Refused(f"the manifest {MANIFEST}: {exc}") from None
    out("urls", len(lines))
    out("domains", len({domain for _, domain, _ in lines}))

    try:
        removed = load_removed_urls(normalise)   # SKILLFORGE_DENY_LIST; an unreadable list is an error, never empty
    except DenyListError as exc:
        raise Refused(str(exc)) from None
    out("deny_list_entries", len(removed))
    out("deny_listed", sum(1 for url, _, _ in lines if url in removed))

    fixture = load_fixture(DEFAULT_FIXTURE)
    seed_urls = {page["url"] for page in fixture["pages"]}
    seed_urls |= {normalise(url) for url in seed_urls}
    overlap = sum(1 for url, _, _ in lines if url in seed_urls or normalise(url) in seed_urls)
    out("seed_overlap", overlap)
    if overlap:
        raise Refused(f"{overlap} manifest URL(s) are pages of the starter seed: removing the seed would remove them")

    kb = PipelineConfig(pipeline_version=PIPELINE_VERSION, embedding_version=adapter.EMBEDDING_VERSION,
                        extract_config=adapter.default_extract_config())
    seed = pipeline_config(fixture)
    row = conn.execute("SELECT chunk_config_hash, embedding_version FROM knowledge.active_config").fetchone()
    if row is None:
        state = "empty"
    elif tuple(row) == (kb.chunk_config_hash(), kb.embedding_version):
        state = "kb"
    elif tuple(row) == (seed.chunk_config_hash(), seed.embedding_version):
        state = "seed"
    else:
        state = "other"
    out("active_config", state)
    return state


def run_seed(*args: str) -> tuple[int, dict[str, int]]:
    """seed_knowledge with fixed arguments. Its log goes on to stderr; the counts of its JSON line come back."""
    argv = [sys.executable, "-m", "skillforge_data.seed_knowledge", *args]
    log("running: " + " ".join(argv[1:]))
    done = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
    sys.stderr.write(done.stdout + done.stderr)
    found: dict[str, int] = {}
    for line in (done.stdout + done.stderr).splitlines():
        start = line.find('{"')
        if start < 0:
            continue
        try:
            record = json.loads(line[start:])
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("event") == "seed_knowledge":
            found = {key: value for key, value in record.items() if isinstance(value, int) and not isinstance(value, bool)}
    return done.returncode, found


def run_ingest(limit: int) -> tuple[int, dict]:
    """DE's ingest with fixed arguments. Its log streams to stderr; its one JSON object (stdout) comes back."""
    argv = [sys.executable, "-m", "skillforge_data.ingest", "--manifest", MANIFEST,
            "--pipeline-version", PIPELINE_VERSION, "--limit", str(limit)]
    log("running: " + " ".join(argv[1:]))
    done = subprocess.run(argv, stdout=subprocess.PIPE, stderr=None, text=True, check=False)
    report: dict = {}
    for line in reversed(done.stdout.splitlines()):
        if line.startswith("{"):
            try:
                report = json.loads(line)
            except ValueError:
                pass
            break
    return done.returncode, report


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[1] not in ("dry-run", "apply") or not argv[2].isdigit() or not 1 <= int(argv[2]) <= 999:
        log("usage: steps.py <dry-run|apply> <limit 1-999>")
        return 3
    apply, limit = argv[1] == "apply", int(argv[2])
    started = time.monotonic()

    conn = connect()
    if conn is None:
        out("db", "unreachable")
        out("status", "refused")
        return 3
    with conn:
        before = counts(conn)
        print_counts(before, "before")
        try:
            state = preflight(conn, limit)
        except Refused as exc:
            log(f"refused, nothing was changed: {exc}")
            out("status", "refused")
            return 3
    out("seconds_preflight", round(time.monotonic() - started))
    if state == "other":
        log("active_config is neither empty, the starter seed's nor kb-2027-01's: nothing was removed or fetched")
        out("status", "refused_active_config")
        return 2

    # The seed first: its own dry run (rolled back) or the real removal.
    step = time.monotonic()
    rc, removed = run_seed("--remove", *(["--apply"] if apply else []))
    for key in SEED_REMOVE_COUNTS:
        if key in removed:
            out(f"seed_{key}", removed[key])
    out("seed_remove_exit", rc)
    out("seconds_seed_remove", round(time.monotonic() - step))
    if rc != 0:
        log(f"seed_knowledge --remove exited {rc}: the ingest did not run")
        out("status", "failed")
        return 1
    if not apply:
        log("DRY RUN: nothing was fetched or written (the seed's removal was rolled back)")
        out("status", "dry_run")
        out("seconds_steps", round(time.monotonic() - started))
        return 0

    step = time.monotonic()
    ingest_rc, report = run_ingest(limit)
    out("ingest_exit", ingest_rc)
    for key in INGEST_COUNTS:
        value = report.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            out(key, value)
    out("seconds_ingest", round(time.monotonic() - step))

    reseeded = 0
    with connect() or _unreachable() as conn:
        after = counts(conn)
    if after["visible_chunks"] == 0:
        # Nothing to show at all (every page failed, say): the starter set again, as deploy.sh's --if-empty does.
        step = time.monotonic()
        seed_rc, _ = run_seed("--apply", "--if-empty")
        out("reseed_exit", seed_rc)
        out("seconds_reseed", round(time.monotonic() - step))
        reseeded = 1 if seed_rc == 0 else 0
        with connect() or _unreachable() as conn:
            after = counts(conn)
    out("reseeded", reseeded)
    print_counts(after, "after")
    out("seconds_steps", round(time.monotonic() - started))

    if after["crawl_sources"] < before["crawl_sources"]:
        log(f"ALARM: crawled sources went from {before['crawl_sources']} to {after['crawl_sources']}")
        out("status", "crawled_rows_lost")
        return 5
    status = report.get("status")
    out("status", status if status in INGEST_STATUSES else "failed")
    if ingest_rc == 0:
        return 0
    return 2 if ingest_rc == 2 else 1


def _unreachable():
    out("db", "unreachable")
    raise SystemExit(1)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
