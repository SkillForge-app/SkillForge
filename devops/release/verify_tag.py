"""Is this release tag one we trust? Run before anything from the tag runs (release.yml's meta, deploy-staging's gate).

    python3 devops/release/verify_tag.py vX.Y.Z[-rc.N]

It fetches the tag and main itself, from the repository on GitHub, into a throwaway repository (commits and tags
only, no file contents), so the caller's checkout can't change the answer. Then it checks, and exits 1 at the first
check that fails:

  1. annotated   refs/tags/<tag> is a tag object, named <tag>, pointing straight at a commit. A lightweight tag
                 is a bare ref anyone with push access could have made: releases are annotated (devops/release.md).
  2. on main     the tag's commit is reachable from main: every release was merged through main's pull request
                 review and its CI. (Pre-releases from other branches are no longer allowed.)
  3. signature   if the tag is signed (PGP, SSH or X.509), GitHub must say the signature is verified. An unsigned
                 tag passes: signing is not required yet (devops/release.md, "Tag trust").
  4. ruleset     an active tag ruleset on this repository covers the tag, has the `creation` rule, and lets only
                 organization owners bypass it: only org owners can have created the tag. Read through the API;
                 GitHub shows a ruleset's bypass list only to a token with Administration: read, so
                 RULESET_READ_TOKEN must be one. Without it this check fails: it never assumes.

On success it prints the tag object and the commit, and with GITHUB_OUTPUT set, writes tag_object= and commit= there.

Environment: GITHUB_REPOSITORY (owner/name), GITHUB_SERVER_URL (default https://github.com), GITHUB_API_URL
(default https://api.github.com), GH_TOKEN (the workflow's token: the signature check reads the tag through the API),
RULESET_READ_TOKEN (a fine-grained token with Administration: read-only on this repository, nothing else).
Exit codes: 0 trusted, 1 not trusted (the message says which check), 2 usage.
The tests: devops/release/test_verify_tag.py.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

TAG_FORM = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-rc\.[1-9][0-9]*)?")
SIGNATURE_MARKERS = (
    "-----BEGIN PGP SIGNATURE-----",
    "-----BEGIN SSH SIGNATURE-----",
    "-----BEGIN SIGNED MESSAGE-----",  # X.509 (gpgsm)
)
OWNERS = "OrganizationAdmin"

Api = Callable[[str, str], Any]  # (path, which token: "contents" or "rulesets") -> parsed JSON


class Untrusted(Exception):
    """The tag failed a check: nothing from it may run."""


@dataclass(frozen=True)
class Tag:
    name: str
    object: str  # the tag object's id
    commit: str
    text: str  # the tag object as `git cat-file tag` prints it


def git(repo: str, *args: str) -> str:
    done = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise Untrusted(f"git {' '.join(args)}: {done.stderr.strip()[-400:]}")
    return done.stdout.strip()


def fetch(remote: str, tag: str, into: str) -> None:
    """main (commits only) and the tag, from `remote`, into a new bare repository at `into`."""
    subprocess.run(["git", "init", "--quiet", "--bare", into], check=True, capture_output=True)
    for args in (
        ("config", "remote.origin.url", remote),
        ("config", "remote.origin.promisor", "true"),
        ("config", "remote.origin.partialclonefilter", "blob:none"),
        ("config", "extensions.partialClone", "origin"),
    ):
        git(into, *args)
    git(
        into,
        "fetch",
        "--quiet",
        "--no-tags",
        "--filter=blob:none",
        "origin",
        "+refs/heads/main:refs/verify/main",
        f"+refs/tags/{tag}:refs/verify/tag",
    )


def annotated(repo: str, name: str) -> Tag:
    """Check 1: an annotated tag named `name`, straight on a commit."""
    kind = git(repo, "cat-file", "-t", "refs/verify/tag")
    if kind != "tag":
        raise Untrusted(f"{name} is a lightweight tag (a bare {kind} ref); releases are annotated tags (git tag -a)")
    obj = git(repo, "rev-parse", "refs/verify/tag")
    text = git(repo, "cat-file", "tag", obj)
    headers = dict(line.split(" ", 1) for line in text.split("\n\n", 1)[0].splitlines() if " " in line)
    if headers.get("tag") != name:
        raise Untrusted(f"refs/tags/{name} holds a tag object named {headers.get('tag')!r}, not {name!r}")
    if headers.get("type") != "commit":
        raise Untrusted(f"{name} points at a {headers.get('type')}, not straight at a commit")
    return Tag(name=name, object=obj, commit=headers["object"], text=text)


def on_main(repo: str, tag: Tag) -> None:
    """Check 2: the tag's commit is reachable from main."""
    done = subprocess.run(
        ["git", "-C", repo, "merge-base", "--is-ancestor", tag.commit, "refs/verify/main"],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode == 1:
        raise Untrusted(f"{tag.name}'s commit {tag.commit} is not on main: releases are tagged on main only")
    if done.returncode != 0:
        raise Untrusted(f"could not check {tag.name} against main: {done.stderr.strip()[-300:]}")


def signed(tag: Tag) -> bool:
    head, _, body = tag.text.partition("\n\n")
    return any(line.startswith("gpgsig") for line in head.splitlines()) or any(m in body for m in SIGNATURE_MARKERS)


def signature(api: Api, repo_name: str, tag: Tag) -> str:
    """Check 3: 'unsigned', or 'verified' (GitHub verified the signature); anything else is Untrusted."""
    if not signed(tag):
        return "unsigned"
    data = api(f"/repos/{repo_name}/git/tags/{tag.object}", "contents")
    verification = (data.get("verification") or {}) if isinstance(data, dict) else {}
    if verification.get("verified") is not True:
        raise Untrusted(
            f"{tag.name} is signed, but GitHub does not verify the signature ({verification.get('reason', 'no answer')})"
        )
    return "verified"


def covers(ruleset: dict[str, Any], ref: str) -> bool:
    names = (ruleset.get("conditions") or {}).get("ref_name") or {}
    include, exclude = names.get("include") or [], names.get("exclude") or []

    def match(pattern: str) -> bool:
        return pattern == "~ALL" or fnmatch.fnmatchcase(ref, pattern)

    return any(map(match, include)) and not any(map(match, exclude))


def ruleset(api: Api, repo_name: str, tag: Tag) -> str:
    """Check 4: an active tag ruleset covering the tag, with `creation`, that only organization owners bypass. Returns
    its name."""
    ref = f"refs/tags/{tag.name}"
    summaries: list[dict[str, Any]] = []
    page = 1
    while True:
        batch = api(f"/repos/{repo_name}/rulesets?includes_parents=true&per_page=100&page={page}", "rulesets")
        if not isinstance(batch, list):
            raise Untrusted("the rulesets API did not answer with a list")
        summaries += batch
        if len(batch) < 100:
            break
        page += 1
    seen: list[str] = []
    for summary in summaries:
        if summary.get("target") != "tag" or summary.get("enforcement") != "active":
            continue
        full = api(f"/repos/{repo_name}/rulesets/{summary['id']}", "rulesets")
        if full.get("enforcement") != "active" or not covers(full, ref):
            continue
        if not any(rule.get("type") == "creation" for rule in full.get("rules") or []):
            continue
        actors = full.get("bypass_actors")
        if actors is None:
            raise Untrusted(
                f"ruleset {full.get('name')!r} hides its bypass list from this token: RULESET_READ_TOKEN must have"
                " Administration: read-only on the repository"
            )
        others = sorted({a.get("actor_type", "?") for a in actors if a.get("actor_type") != OWNERS})
        if not others:
            return str(full.get("name"))
        seen.append(f"{full.get('name')} (also bypassed by {', '.join(others)})")
    raise Untrusted(
        f"no active tag ruleset restricts creating {ref} to organization owners"
        + (f": {'; '.join(seen)}" if seen else " (devops/github/ruleset-release-tags-create.json, setup-org.sh)")
    )


def github_api(base: str, tokens: dict[str, str]) -> Api:
    def get(path: str, which: str) -> Any:
        token = tokens.get(which, "")
        if not token:
            name = "RULESET_READ_TOKEN" if which == "rulesets" else "GH_TOKEN"
            raise Untrusted(f"{name} is not set: the {which} check reads the API and never assumes")
        request = urllib.request.Request(
            base.rstrip("/") + path,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "skillforge-verify-tag",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as answer:  # noqa: S310 - https only, from the environment
                return json.load(answer)
        except urllib.error.HTTPError as exc:
            raise Untrusted(f"GET {path}: HTTP {exc.code} (token: {which})") from exc
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise Untrusted(f"GET {path}: {type(exc).__name__}") from exc

    return get


def verify(name: str, remote: str, repo_name: str, api: Api) -> dict[str, str]:
    if not TAG_FORM.fullmatch(name):
        raise Untrusted(f"{name!r} is not vX.Y.Z or vX.Y.Z-rc.N")
    with tempfile.TemporaryDirectory(prefix="verify-tag-") as tmp:
        repo = os.path.join(tmp, "repo.git")
        fetch(remote, name, repo)
        tag = annotated(repo, name)
        on_main(repo, tag)
    sig = signature(api, repo_name, tag)
    rules = ruleset(api, repo_name, tag)
    return {"tag": name, "tag_object": tag.object, "commit": tag.commit, "signature": sig, "ruleset": rules}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("tag")
    parser.add_argument("--remote", help="where to fetch from (default: GITHUB_SERVER_URL/GITHUB_REPOSITORY.git)")
    args = parser.parse_args(argv)
    repo_name = os.environ.get("GITHUB_REPOSITORY", "")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo_name):
        parser.error("GITHUB_REPOSITORY must be owner/name")
    remote = args.remote or f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{repo_name}.git"
    api = github_api(
        os.environ.get("GITHUB_API_URL", "https://api.github.com"),
        {"contents": os.environ.get("GH_TOKEN", ""), "rulesets": os.environ.get("RULESET_READ_TOKEN", "")},
    )
    try:
        result = verify(args.tag, remote, repo_name, api)
    except Untrusted as exc:
        prefix = "::error::" if os.environ.get("GITHUB_ACTIONS") == "true" else "verify-tag: "
        print(f"{prefix}{args.tag} is not trusted, so nothing from it runs: {exc}", flush=True)
        return 1
    print(
        f"verify-tag: {result['tag']} trusted: annotated (tag object {result['tag_object']}), commit {result['commit']}"
        f" on main, signature {result['signature']}"
        + (" (not required yet: devops/release.md)" if result["signature"] == "unsigned" else "")
        + f", created under ruleset {result['ruleset']!r} (organization owners only)",
        flush=True,
    )
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"tag_object={result['tag_object']}\ncommit={result['commit']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
