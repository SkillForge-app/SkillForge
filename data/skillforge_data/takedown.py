"""DE-13: "remove this URL", for a takedown request about a page that mentions people (docs/remove-url.md).

    python -m skillforge_data.takedown URL --deny-list FILE --audit FILE            # dry run: counts only, nothing written
    python -m skillforge_data.takedown URL --deny-list FILE --audit FILE --apply

It deletes the `sources` row (documents, chunks, embeddings and source_domains go with it by cascade), adds the URL to the
deny-list and writes one audit line. It deletes **no object**: raw and clean objects are then referenced by nothing, and
`storage.jobs.sweep_orphans` removes them once they are 24 hours old. Order: deny-list first (so that a crawl cannot put the page
back while it is being removed), then the database, then the audit line.

A crawl and a re-fetch read that file by themselves, once when they start (`load_removed_urls`): its path is in `SKILLFORGE_DENY_LIST`, which
is also the default of `--deny-list`. Without a readable file they do not start.

The deny-list is a text file with one sha256 per line, of the canonical URL. It holds no URL, because a URL can itself name a person.
(A hash of a URL is not anonymous: whoever guesses the URL can check it.) No schema is involved.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import psycopg

from .dedup import promote_duplicates
from .interfaces import NormaliseUrl

logger = logging.getLogger("skillforge_data.takedown")

_LINE = re.compile(r"[0-9a-f]{64}")
DENY_LIST_ENV = "SKILLFORGE_DENY_LIST"          # where the file of removed URLs is: remove-url writes it, a run reads it


class DenyListError(RuntimeError):
    """The list of removed URLs could not be read. Nothing may be fetched."""


def url_sha256(url: str, normalise_url: NormaliseUrl) -> str:
    """The key of a URL in the deny-list and in the audit line. Raises ValueError for anything that is not http(s)."""
    return hashlib.sha256(normalise_url(url).encode("utf-8")).hexdigest()


class UrlDenyList:
    """URLs that must never be requested again. `url in deny_list` reads the file each time, so a running crawler sees new lines.

    A missing file is an error, not an empty list: with a wrong path every removed page would be fetched again without a word.
    Only the code that adds the first entry passes `create=True`.
    """

    def __init__(self, path: str | Path, normalise_url: NormaliseUrl, *, create: bool = False) -> None:
        self.path = Path(path)
        self._normalise = normalise_url
        self._create = create
        if not create and not self.path.is_file():
            raise FileNotFoundError(f"no deny-list file at {self.path}")

    def __contains__(self, url: object) -> bool:
        try:
            key = url_sha256(str(url), self._normalise)
        except ValueError:
            return False                                      # not an http(s) URL: nothing here can name it
        return key in self._keys()

    def add(self, url: str) -> None:
        key = url_sha256(url, self._normalise)
        if key in self._keys():
            return
        with self.path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(key + "\n")

    def _keys(self) -> set[str]:
        if self._create and not self.path.exists():
            return set()
        lines = [line.strip() for line in self.path.read_text(encoding="utf-8").splitlines()]
        for number, line in enumerate(lines, start=1):
            if line and not _LINE.fullmatch(line):
                # the content is not repeated in the message: it may be a URL that names a person
                raise ValueError(f"{self.path}: line {number} is not a sha256")
        return {line for line in lines if line}


class RemovedUrls:
    """The list as it was when a run started. `url in removed` with today's normalisation, like `UrlDenyList`."""

    def __init__(self, keys: frozenset[str], normalise_url: NormaliseUrl | None) -> None:
        self._keys = keys
        self._normalise = normalise_url

    def __len__(self) -> int:
        return len(self._keys)

    def __contains__(self, url: object) -> bool:
        if not self._keys:
            return False                                      # nothing was ever removed: nothing to compare
        try:
            return url_sha256(str(url), self._normalise) in self._keys
        except ValueError:
            return False                                      # not an http(s) URL: nothing here can name it


def load_removed_urls(normalise_url: NormaliseUrl | None = None, path: str | Path | None = None) -> RemovedUrls:
    """Read the list for one run: `path`, else `SKILLFORGE_DENY_LIST`. Raises DenyListError; an unknown list is never an empty one.

    Without `normalise_url`, AI's is used (needed only when the list is not empty).
    """
    path = path or os.environ.get(DENY_LIST_ENV)
    if not path:
        raise DenyListError(f"no list of removed URLs: set {DENY_LIST_ENV} to the file remove-url writes (an empty file if nothing was removed)")
    try:
        keys = frozenset(UrlDenyList(path, normalise_url)._keys())          # a missing file or a folder is an error here
    except (OSError, ValueError) as exc:                                    # ValueError: a line that is not a hash, or not text
        raise DenyListError(f"the list of removed URLs at {path} cannot be read ({type(exc).__name__})") from None
    if keys and normalise_url is None:
        try:
            from .adapters.ai import make_normalise_url
            normalise_url = make_normalise_url()
            normalise_url("https://example.invalid/")                       # fail now, not at the first page
        except ImportError as exc:
            raise DenyListError(f"AI's normalise_url is needed to compare URLs with the list ({type(exc).__name__})") from None
    return RemovedUrls(keys, normalise_url)


def give_to_fetcher(fetcher: object, removed: RemovedUrls) -> None:
    """So that a redirect to a removed URL is not followed. A fetcher of another kind has to offer `use_removed_urls` for that."""
    use = getattr(fetcher, "use_removed_urls", None)
    if use is not None:
        use(removed)


@dataclass
class RemovalReport:
    applied: bool
    found: bool                      # a source row with this URL existed
    url_sha256: str
    documents: int = 0
    chunks: int = 0
    embeddings: int = 0
    raw_objects: int = 0             # referenced by this source only: left to the orphan sweep
    clean_objects: int = 0           # left to the orphan sweep
    raw_shared: int = 0              # also used by another source (same host, same bytes): these objects stay
    # Other sources whose page is a hidden copy of this one: removing this one makes one of them visible in search.
    visible_copies: list[str] = field(default_factory=list)

    def audit(self, at: datetime) -> dict[str, object]:
        """The audit line: counts and a hash. No URL, no host, no name, no e-mail, no free text."""
        line = asdict(self)
        del line["applied"]
        line["visible_copies"] = len(self.visible_copies)
        return {"at": at.isoformat(), "action": "remove_url", **line}


class CopiesWouldSurface(Exception):
    """Nothing was changed: hidden copies of the page would appear in search. Remove them first, or accept it."""

    def __init__(self, report: RemovalReport) -> None:
        super().__init__(f"{len(report.visible_copies)} hidden copy/copies of the page would appear in search; nothing was changed")
        self.report = report


def remove_url(
    conn: psycopg.Connection,
    url: str,
    *,
    normalise_url: NormaliseUrl,
    deny_list_path: str | Path,
    audit_path: str | Path,
    apply: bool = False,
    accept_copies: bool = False,
    now: datetime | None = None,
) -> RemovalReport:
    """Remove one URL. `apply=False` (the default) only counts: nothing is written to the database or to any file.

    A URL with no source row is still added to the deny-list and audited (`found` is False: check the spelling).
    """
    canonical = normalise_url(url)
    key = url_sha256(url, normalise_url)
    report = RemovalReport(applied=False, found=False, url_sha256=key)
    with conn.transaction():
        row = conn.execute("SELECT id FROM knowledge.sources WHERE url = %s FOR UPDATE", (canonical,)).fetchone()
        document_ids: list = []
        if row is not None:
            source_id = row[0]
            report.found = True
            document_ids = _count(conn, source_id, report)
        if not apply:
            return report
        if report.visible_copies and not accept_copies:
            raise CopiesWouldSurface(report)

        Path(audit_path).open("a", encoding="utf-8").close()       # fail before deleting if the audit cannot be written
        UrlDenyList(deny_list_path, normalise_url, create=True).add(url)
        if row is not None:
            promote_duplicates(conn, document_ids)
            conn.execute("DELETE FROM knowledge.sources WHERE id = %s", (source_id,))
    # Written after the commit: the line says "removed", so it must not exist for a transaction that failed.
    report.applied = True
    with Path(audit_path).open("a", encoding="utf-8", newline="\n") as audit:
        audit.write(json.dumps(report.audit(now or datetime.now(UTC))) + "\n")
    logger.info("removed a URL (sha256 %s): %d documents, %d chunks", key, report.documents, report.chunks)
    return report


def _count(conn: psycopg.Connection, source_id, report: RemovalReport) -> list:
    rows = conn.execute(
        "SELECT id, raw_object_key, clean_object_key FROM knowledge.documents WHERE source_id = %s", (source_id,)
    ).fetchall()
    document_ids = [r[0] for r in rows]
    report.documents = len(rows)
    report.chunks, report.embeddings = conn.execute(
        "SELECT count(DISTINCT c.id), count(e.id) FROM knowledge.chunks c "
        "LEFT JOIN knowledge.embeddings e ON e.chunk_id = c.id WHERE c.document_id = ANY(%s)", (document_ids,)
    ).fetchone()
    raw_keys = sorted({r[1] for r in rows if r[1]})
    report.raw_shared = conn.execute(
        "SELECT count(DISTINCT raw_object_key) FROM knowledge.documents WHERE raw_object_key = ANY(%s) AND source_id <> %s",
        (raw_keys, source_id),
    ).fetchone()[0]
    report.raw_objects = len(raw_keys) - report.raw_shared
    report.clean_objects = sum(1 for r in rows if r[2])
    report.visible_copies = [r[0] for r in conn.execute(
        "SELECT DISTINCT s.url FROM knowledge.documents d JOIN knowledge.sources s ON s.id = d.source_id "
        "WHERE d.duplicate_of = ANY(%s) AND d.source_id <> %s AND d.is_current AND d.quality_ok ORDER BY s.url",
        (document_ids, source_id),
    ).fetchall()]
    return document_ids


def main(argv: Sequence[str] | None = None, *, conn: psycopg.Connection | None = None,
         normalise_url: NormaliseUrl | None = None) -> int:
    """Exit code 0: done (or dry run). 2: refused, because hidden copies would appear in search."""
    parser = argparse.ArgumentParser(prog="python -m skillforge_data.takedown", description="Remove one URL (takedown request).")
    parser.add_argument("url")
    parser.add_argument("--deny-list", default=os.environ.get(DENY_LIST_ENV),
                        help=f"file of sha256 of removed URLs, which every crawl reads; default: {DENY_LIST_ENV}")
    parser.add_argument("--audit", required=True, help="file the audit line is appended to")
    parser.add_argument("--apply", action="store_true", help="really remove (the default is a dry run)")
    parser.add_argument("--accept-copies", action="store_true", help="remove although a hidden copy will appear in search")
    args = parser.parse_args(argv)
    if not args.deny_list:
        parser.error(f"give --deny-list or set {DENY_LIST_ENV}")
    if normalise_url is None:
        from .adapters.ai import (
            make_normalise_url,  # AI's normalise_url: the URL must be spelled as the pipeline stored it
        )
        normalise_url = make_normalise_url()

    own = conn is None
    if own:
        database_url = os.environ.get("DATABASE_URL")
        if not database_url:
            parser.error("set DATABASE_URL")
        conn = psycopg.connect(database_url.replace("postgresql+psycopg://", "postgresql://"), autocommit=True)
    try:
        try:
            report = remove_url(
                conn, args.url, normalise_url=normalise_url, deny_list_path=args.deny_list, audit_path=args.audit,
                apply=args.apply, accept_copies=args.accept_copies,
            )
            code = 0
        except CopiesWouldSurface as exc:
            report, code = exc.report, 2
            print(f"refused: {exc}. Remove each copy first, or pass --accept-copies.")
    finally:
        if own:
            conn.close()
    if not args.apply:
        print("dry run: nothing was changed")
    if not report.found:
        print("no source is stored under this URL: check the spelling (http or https, www, query)")
    print(json.dumps(asdict(report), indent=1))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
