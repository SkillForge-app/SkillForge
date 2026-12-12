#!/usr/bin/env python3
"""CHANGELOG.md sections from merged PR titles (OPS-15, devops/release.md). Standard library and git only.

    python3 devops/release/changelog.py notes   vX.Y.Z[-rc.N] [--rev REV]  # print the section
    python3 devops/release/changelog.py update  vX.Y.Z[-rc.N] [--rev REV]  # write it into CHANGELOG.md
    python3 devops/release/changelog.py check   vX.Y.Z[-rc.N] [--rev REV]  # CHANGELOG.md matches git
    python3 devops/release/changelog.py section vX.Y.Z[-rc.N]              # print CHANGELOG.md's section
    python3 devops/release/changelog.py --selftest

REV defaults to the tag when it exists, else HEAD. The entries are the merge commits whose subject ends in
"(#N)" (GitHub's merge commit title is the PR title), from the previous FINAL release tag that is an ancestor
of REV, up to REV. The first release lists the whole history.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

TAG_RE = re.compile(r"^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-rc\.([1-9]\d*))?$")
PR_SUBJECT_RE = re.compile(r"^(?P<title>.+?) \(#(?P<number>\d+)\)$")
ENTRY_PR_RE = re.compile(r"\(\[#(\d+)\]\(")
HEADING_RE = re.compile(r"^## (v\S+)", re.MULTILINE)
DEFAULT_FILE = "CHANGELOG.md"
HEADER = """# Changelog

One section per release tag, newest first: the pull requests merged since the previous final release.
Written by `python3 devops/release/changelog.py update <tag>` (devops/release.md). Entries may be reworded;
keep each `(#N)` link, because the release workflow checks the list against git.
"""

# Title prefix -> group, in the order the groups are printed.
GROUPS = [
    ("AI", re.compile(r"^AI\b")),
    ("Backend", re.compile(r"^(BE\b|feat\(backend\)|fix\(backend\))")),
    ("Data Engineering", re.compile(r"^DE\b")),
    ("Frontend", re.compile(r"^(FE\b|feat\(frontend\)|fix\(frontend\))")),
    ("DevOps", re.compile(r"^OPS\b")),
    ("Dependencies", re.compile(r"^(chore|build)\(deps\)")),
]
OTHER = "Other"


class ReleaseError(Exception):
    pass


@dataclass(frozen=True)
class Version:
    major: int
    minor: int
    patch: int
    rc: int | None

    @classmethod
    def parse(cls, tag: str) -> Version:
        m = TAG_RE.match(tag)
        if not m:
            raise ReleaseError(f"'{tag}' is not vX.Y.Z or vX.Y.Z-rc.N (devops/release.md)")
        rc = m.group(4)
        return cls(int(m.group(1)), int(m.group(2)), int(m.group(3)), int(rc) if rc else None)

    @property
    def final(self) -> bool:
        return self.rc is None

    @property
    def core(self) -> tuple[int, int, int]:
        return (self.major, self.minor, self.patch)


@dataclass(frozen=True)
class Entry:
    number: int
    title: str
    commit: str

    @property
    def group(self) -> str:
        for name, pattern in GROUPS:
            if pattern.search(self.title):
                return name
        return OTHER


def git(*args: str, cwd: Path | None = None) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=False
    )
    if result.returncode != 0:
        raise ReleaseError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def resolve(rev: str, cwd: Path | None = None) -> str:
    return git("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", cwd=cwd).strip()


def default_rev(tag: str, cwd: Path | None = None) -> str:
    try:
        return resolve(f"refs/tags/{tag}", cwd)
    except ReleaseError:
        return resolve("HEAD", cwd)


def previous_final(version: Version, rev: str, cwd: Path | None = None) -> str | None:
    """The newest final release tag below `version` that is an ancestor of rev, or None."""
    best: tuple[tuple[int, int, int], str] | None = None
    for tag in git("tag", "--merged", rev, "--list", "v*", cwd=cwd).split():
        try:
            other = Version.parse(tag)
        except ReleaseError:
            continue
        if other.final and other.core < version.core and (best is None or other.core > best[0]):
            best = (other.core, tag)
    return best[1] if best else None


def entries(rev: str, since: str | None, cwd: Path | None = None) -> list[Entry]:
    """Merged PRs in since..rev, oldest first."""
    spec = [rev] if since is None else [rev, f"^{since}"]
    out = git("log", "--merges", "--reverse", "--format=%H%x1f%s%x1e", *spec, cwd=cwd)
    found: dict[int, Entry] = {}
    for record in out.split("\x1e"):
        record = record.strip()
        if not record:
            continue
        commit, subject = record.split("\x1f", 1)
        m = PR_SUBJECT_RE.match(subject.strip())
        if m:
            number = int(m.group("number"))
            found.setdefault(number, Entry(number, m.group("title"), commit))
    return list(found.values())


def repo_url(cwd: Path | None = None) -> str:
    if os.environ.get("GITHUB_REPOSITORY"):
        server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
        return f"{server}/{os.environ['GITHUB_REPOSITORY']}"
    url = git("remote", "get-url", "origin", cwd=cwd).strip()
    m = re.match(r"^(?:https://github\.com/|git@github\.com:)([^/]+/[^/]+?)(?:\.git)?$", url)
    if not m:
        raise ReleaseError(f"origin is not a GitHub URL ({url}); set GITHUB_REPOSITORY=owner/repo")
    return f"https://github.com/{m.group(1)}"


def render(tag: str, rev: str, cwd: Path | None = None) -> str:
    version = Version.parse(tag)
    since = previous_final(version, rev, cwd)
    found = entries(rev, since, cwd)
    date = git("log", "-1", "--format=%cs", rev, cwd=cwd).strip()
    url = repo_url(cwd)
    lines = [f"## {tag} ({date})", ""]
    lines.append(f"Since {since}." if since else "The first release: every pull request so far.")
    if not found:
        lines += ["", "No pull requests were merged."]
    for name in [g for g, _ in GROUPS] + [OTHER]:
        group = [e for e in found if e.group == name]
        if group:
            lines += ["", f"### {name}", ""]
            lines += [f"- {e.title} ([#{e.number}]({url}/pull/{e.number}))" for e in group]
    return "\n".join(lines) + "\n"


def split_sections(text: str) -> tuple[str, dict[str, str], list[str]]:
    """(header, {tag: section text}, tags in file order)."""
    matches = list(HEADING_RE.finditer(text))
    if not matches:
        return text, {}, []
    header = text[: matches[0].start()]
    sections, order = {}, []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sections[m.group(1)] = text[m.start() : end].rstrip("\n") + "\n"
        order.append(m.group(1))
    return header, sections, order


def section_of(tag: str, path: Path) -> str:
    if not path.exists():
        raise ReleaseError(f"{path} does not exist: run `changelog.py update {tag}` and commit it")
    _, sections, _ = split_sections(path.read_text(encoding="utf-8"))
    if tag not in sections:
        raise ReleaseError(f"{path} has no section for {tag}: run `changelog.py update {tag}` and commit it")
    return sections[tag]


def update(tag: str, rev: str, path: Path, cwd: Path | None = None) -> None:
    new = render(tag, rev, cwd)
    text = path.read_text(encoding="utf-8") if path.exists() else HEADER
    header, sections, order = split_sections(text)
    if not header.strip():
        header = HEADER
    sections[tag] = new
    if tag not in order:
        order.insert(0, tag)
    body = "\n".join(sections[t] for t in order)
    path.write_text(header.rstrip("\n") + "\n\n" + body, encoding="utf-8", newline="\n")


def check(tag: str, rev: str, path: Path, cwd: Path | None = None) -> list[str]:
    """Problems with CHANGELOG.md's section for tag; empty when it matches git."""
    Version.parse(tag)
    listed = [int(n) for n in ENTRY_PR_RE.findall(section_of(tag, path))]
    expected = {e.number: e for e in entries(rev, previous_final(Version.parse(tag), rev, cwd), cwd)}
    problems = []
    duplicates = sorted({n for n in listed if listed.count(n) > 1})
    if duplicates:
        problems.append(f"listed twice: {', '.join(f'#{n}' for n in duplicates)}")
    extra = sorted(set(listed) - set(expected))
    if extra:
        problems.append(f"listed, but not merged in this release: {', '.join(f'#{n}' for n in extra)}")
    # The changelog PR can't list itself (its number isn't known yet). It is the one PR that may be missing,
    # and only when its merge commit is the release's commit and that merge changed the changelog.
    rev_commit = resolve(rev, cwd)
    changelog_pr = None
    if any(e.commit == rev_commit for e in expected.values()):
        changed = git("diff", "--name-only", f"{rev_commit}^1", rev_commit, cwd=cwd).split()
        if path.name in changed:
            changelog_pr = rev_commit
    missing = [n for n in sorted(set(expected) - set(listed)) if expected[n].commit != changelog_pr]
    if missing:
        problems.append(
            f"merged, but missing from {path.name}: {', '.join(f'#{n}' for n in missing)} "
            f"(run `changelog.py update {tag}` on an up-to-date branch)"
        )
    return problems


# ------------------------------------------------------------------ self-test


def selftest() -> int:
    failures = 0

    def expect(name: str, ok: bool) -> None:
        nonlocal failures
        print(f"{'ok  ' if ok else 'FAIL'} {name}")
        failures += 0 if ok else 1

    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        env = {"GIT_AUTHOR_DATE": "2026-12-01T12:00:00Z", "GIT_COMMITTER_DATE": "2026-12-01T12:00:00Z"}
        os.environ.update(env)
        os.environ.pop("GITHUB_REPOSITORY", None)
        g = lambda *a: git("-c", "user.name=t", "-c", "user.email=t@example.invalid", *a, cwd=repo)  # noqa: E731
        g("init", "-q", "-b", "main")
        g("remote", "add", "origin", "https://github.com/example/demo.git")
        g("commit", "-q", "--allow-empty", "-m", "start")

        def pr(number: int, title: str, base: str = "main") -> None:
            branch = f"pr{number}"
            g("checkout", "-q", "-b", branch, base)
            g("commit", "-q", "--allow-empty", "-m", f"work for {number}")
            g("checkout", "-q", base)
            g("merge", "-q", "--no-ff", branch, "-m", f"{title} (#{number})")

        pr(1, "OPS-01: monorepo")
        pr(2, "AI: gateway")
        g("checkout", "-q", "-b", "dept")
        pr(3, "DE-01: schema", base="dept")
        g("checkout", "-q", "main")
        g("merge", "-q", "--no-ff", "dept", "-m", "Merge branch 'dept'")  # not a PR: left out
        pr(4, "Data Engineering into main", base="main")
        g("tag", "-a", "v0.1.0", "-m", "v0.1.0")
        pr(5, "chore(deps): bump things")
        pr(6, "feat(frontend): page")
        pr(7, "something else")

        cl = repo / DEFAULT_FILE
        first = render("v0.1.0", "v0.1.0", repo)
        expect("the first release lists every PR", all(f"[#{n}]" in first for n in (1, 2, 3, 4)))
        expect("the first release says so", "The first release" in first)
        expect("a merge without (#N) is left out", "Merge branch" not in first)
        expect("titles are grouped", first.index("### AI") < first.index("### Data Engineering")
               < first.index("### DevOps") < first.index("### Other"))
        expect("links go to the PR", "(https://github.com/example/demo/pull/2)" in first)

        rc = render("v0.2.0-rc.1", "HEAD", repo)
        expect("an rc counts from the previous final release", "Since v0.1.0." in rc and "[#4]" not in rc
               and all(f"[#{n}]" in rc for n in (5, 6, 7)))
        expect("groups for deps, frontend, other", all(s in rc for s in ("### Dependencies", "### Frontend", "### Other")))

        update("v0.1.0", "v0.1.0", cl, repo)
        update("v0.2.0-rc.1", "HEAD", cl, repo)
        text = cl.read_text(encoding="utf-8")
        expect("update writes the header once", text.count("# Changelog") == 1)
        expect("newest first", text.index("## v0.2.0-rc.1") < text.index("## v0.1.0"))
        expect("check passes on a fresh update", check("v0.2.0-rc.1", "HEAD", cl, repo) == [])
        update("v0.2.0-rc.1", "HEAD", cl, repo)
        expect("update is idempotent", cl.read_text(encoding="utf-8") == text)

        # The changelog PR itself: its merge commit is the tagged commit, so it may be missing.
        g("add", DEFAULT_FILE)
        g("checkout", "-q", "-b", "release")
        g("commit", "-q", "-m", "changelog")
        g("checkout", "-q", "main")
        g("merge", "-q", "--no-ff", "release", "-m", "Release v0.2.0-rc.1 (#8)")
        expect("the tagged changelog PR may be missing", check("v0.2.0-rc.1", "HEAD", cl, repo) == [])

        pr(9, "AI: merged after the changelog")
        problems = check("v0.2.0-rc.1", "HEAD", cl, repo)
        expect("tagging another PR's merge doesn't excuse that PR", any("#9" in p and "missing" in p for p in problems))
        expect("nor the changelog PR, once it is not the tagged commit", any("#8" in p for p in problems))

        cl.write_text(text.replace("[#5]", "[#55]"), encoding="utf-8")
        problems = check("v0.2.0-rc.1", "HEAD~1", cl, repo)
        expect("an invented entry is caught", any("#55" in p and "not merged" in p for p in problems))

        expect("a missing section is caught", _raises(lambda: check("v0.3.0", "HEAD", cl, repo)))
        for bad in ("0.1.0", "v1.2", "v01.2.3", "v1.2.3-beta.1", "v1.2.3-rc.0", "v1.2.3-rc.1+build"):
            expect(f"rejects the tag {bad}", _raises(lambda b=bad: Version.parse(b)))
        expect("accepts v1.20.3-rc.12", Version.parse("v1.20.3-rc.12").rc == 12)
        for key in env:
            os.environ.pop(key, None)

    print("changelog self-test: " + ("passed" if failures == 0 else f"{failures} FAILED"))
    return 1 if failures else 0


def _raises(fn) -> bool:
    try:
        fn()
    except ReleaseError:
        return True
    return False


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv == ["--selftest"]:
        return selftest()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["notes", "update", "check", "section"])
    parser.add_argument("tag")
    parser.add_argument("--rev", help="the release's commit (default: the tag if it exists, else HEAD)")
    parser.add_argument("--file", default=DEFAULT_FILE, help="the changelog (default: CHANGELOG.md)")
    args = parser.parse_args(argv)
    path = Path(args.file)
    try:
        Version.parse(args.tag)
        if args.command == "section":
            sys.stdout.write(section_of(args.tag, path))
            return 0
        rev = resolve(args.rev) if args.rev else default_rev(args.tag)
        if args.command == "notes":
            sys.stdout.write(render(args.tag, rev))
        elif args.command == "update":
            update(args.tag, rev, path)
            print(f"changelog: wrote the {args.tag} section into {path}")
        else:
            problems = check(args.tag, rev, path)
            for problem in problems:
                print(f"changelog: {args.tag}: {problem}", file=sys.stderr)
            if problems:
                return 1
            print(f"changelog: {path} matches git for {args.tag} (at {rev[:12]})")
    except ReleaseError as exc:
        print(f"changelog: ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
