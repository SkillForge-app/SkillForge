"""DE-13: "remove this URL", for a takedown request about a page that mentions people (docs/remove-url.md).

The deny-list is a text file with one sha256 per line, of the canonical URL. It holds no URL, because a URL can itself name a person.
(A hash of a URL is not anonymous: whoever guesses the URL can check it.) No schema is involved.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .interfaces import NormaliseUrl

_LINE = re.compile(r"[0-9a-f]{64}")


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
