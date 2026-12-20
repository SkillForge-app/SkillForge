"""Tests of verify_tag.py: real git (throwaway repositories, fetched over file://), a fake GitHub API.

    python3 -m unittest discover -s devops/release -p 'test_*.py'
"""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import verify_tag as vt  # noqa: E402

REPO = "SkillForge-app/SkillForge"
# The ruleset as devops/github/ruleset-release-tags-create.json sets it, as the API shows it to an admin-read token.
CREATE = {
    "id": 1,
    "name": "release-tags-create",
    "target": "tag",
    "enforcement": "active",
    "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
    "rules": [{"type": "creation"}],
    "bypass_actors": [{"actor_id": None, "actor_type": "OrganizationAdmin", "bypass_mode": "always"}],
}
IMMUTABLE = {
    "id": 2,
    "name": "release-tags-immutable",
    "target": "tag",
    "enforcement": "active",
    "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
    "rules": [{"type": "update"}, {"type": "deletion"}],
    "bypass_actors": [],
}
BRANCH = {"id": 3, "name": "protect-default-branch", "target": "branch", "enforcement": "active"}
FAKE_SIGNATURE = "-----BEGIN PGP SIGNATURE-----\n\niQEzBAABCAAdFiEE\n-----END PGP SIGNATURE-----\n"


class FakeApi:
    def __init__(self, rulesets=(CREATE, IMMUTABLE, BRANCH), verified=True):
        self.rulesets = {r["id"]: copy.deepcopy(r) for r in rulesets}
        self.verified = verified
        self.calls = []

    def __call__(self, path, which):
        self.calls.append((path, which))
        if "/git/tags/" in path:
            return {"verification": {"verified": self.verified, "reason": "valid" if self.verified else "unknown_key"}}
        if path.startswith(f"/repos/{REPO}/rulesets?"):
            return [{k: r[k] for k in ("id", "name", "target", "enforcement")} for r in self.rulesets.values()]
        return copy.deepcopy(self.rulesets[int(path.rsplit("/", 1)[1])])


class Repo:
    """A throwaway origin: main with two commits, a side branch with one more."""

    def __init__(self, root: Path):
        self.path = root / "origin"
        self.env = {
            **os.environ,
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.invalid",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        self.git("init", "--quiet", "-b", "main", str(self.path), cwd=root)
        self.main1 = self.commit("one")
        self.main2 = self.commit("two")
        self.git("checkout", "--quiet", "-b", "side")
        self.side = self.commit("side")
        self.git("checkout", "--quiet", "main")

    def git(self, *args, cwd=None, stdin=None):
        # Bytes, not text: on Windows text mode would turn the tag's \n into \r\n, which git mktag refuses.
        return (
            subprocess.run(
                ["git", *args],
                cwd=cwd or self.path,
                env=self.env,
                input=stdin.encode() if stdin is not None else None,
                capture_output=True,
                check=True,
            )
            .stdout.decode()
            .strip()
        )

    def commit(self, name):
        (self.path / name).write_text(name)
        self.git("add", name)
        self.git("commit", "--quiet", "-m", name)
        return self.git("rev-parse", "HEAD")

    def annotated(self, name, commit, message=None):
        self.git("tag", "-a", name, "-m", message or name, commit)

    def tag_object(self, name, target, kind="commit", message="m\n"):
        """A tag object made by hand (git mktag), e.g. with a signature block git does not check."""
        text = f"object {target}\ntype {kind}\ntag {name}\ntagger t <t@example.invalid> 1766300000 +0000\n\n{message}"
        return self.git("mktag", stdin=text)

    @property
    def url(self):
        return self.path.resolve().as_uri()


class VerifyTag(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.origin = Repo(Path(self.tmp.name))
        self.api = FakeApi()

    def verify(self, name, api=None):
        return vt.verify(name, self.origin.url, REPO, api or self.api)

    def refused(self, name, pattern, api=None):
        with self.assertRaisesRegex(vt.Untrusted, pattern):
            self.verify(name, api)

    def test_an_annotated_tag_on_main_created_under_the_ruleset_is_trusted(self):
        self.origin.annotated("v0.2.0-rc.1", self.origin.main1)
        result = self.verify("v0.2.0-rc.1")
        self.assertEqual(result["commit"], self.origin.main1)
        self.assertEqual(result["tag_object"], self.origin.git("rev-parse", "refs/tags/v0.2.0-rc.1"))
        self.assertEqual((result["signature"], result["ruleset"]), ("unsigned", "release-tags-create"))
        # Unsigned: the tag is not looked up through the API, only the rulesets are.
        self.assertTrue(all(which == "rulesets" for _path, which in self.api.calls))

    def test_a_lightweight_tag_is_refused(self):
        self.origin.git("tag", "v0.2.0", self.origin.main2)
        self.refused("v0.2.0", "lightweight tag")
        self.assertEqual(self.api.calls, [])

    def test_a_tag_whose_commit_is_not_on_main_is_refused(self):
        self.origin.annotated("v0.2.0-rc.2", self.origin.side)
        self.refused("v0.2.0-rc.2", "is not on main")
        self.assertEqual(self.api.calls, [])

    def test_a_tag_object_under_another_name_is_refused(self):
        obj = self.origin.tag_object("v9.9.9", self.origin.main2)
        self.origin.git("update-ref", "refs/tags/v0.2.0", obj)
        self.refused("v0.2.0", "named 'v9.9.9'")

    def test_a_tag_of_a_tag_is_refused(self):
        self.origin.annotated("v0.1.0", self.origin.main1)
        inner = self.origin.git("rev-parse", "refs/tags/v0.1.0")
        self.origin.git("update-ref", "refs/tags/v0.2.0", self.origin.tag_object("v0.2.0", inner, kind="tag"))
        self.refused("v0.2.0", "points at a tag")

    def test_a_missing_tag_is_refused(self):
        self.refused("v0.3.0", "git fetch")

    def test_a_name_that_is_not_a_release_is_refused_before_any_fetch(self):
        for name in ("v1.2", "v01.2.3", "v1.2.3-beta", "main", "v1.2.3-rc.0"):
            with self.subTest(name):
                self.refused(name, "is not vX.Y.Z")

    def test_a_signed_tag_needs_githubs_verification(self):
        obj = self.origin.tag_object("v0.2.0", self.origin.main2, message="v0.2.0\n" + FAKE_SIGNATURE)
        self.origin.git("update-ref", "refs/tags/v0.2.0", obj)
        self.assertEqual(self.verify("v0.2.0")["signature"], "verified")
        self.assertIn((f"/repos/{REPO}/git/tags/{obj}", "contents"), self.api.calls)
        self.refused("v0.2.0", "does not verify the signature \\(unknown_key\\)", api=FakeApi(verified=False))

    def test_the_ruleset_must_exist_be_active_cover_the_tag_and_restrict_creation(self):
        self.origin.annotated("v0.2.0", self.origin.main2)
        broken = {
            "no ruleset": [IMMUTABLE, BRANCH],
            "evaluate only": [{**CREATE, "enforcement": "evaluate"}],
            "disabled": [{**CREATE, "enforcement": "disabled"}],
            "another pattern": [{**CREATE, "conditions": {"ref_name": {"include": ["refs/tags/release-*"]}}}],
            "the tag excluded": [
                {**CREATE, "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": ["refs/tags/v0.*"]}}}
            ],
            "no creation rule": [{**CREATE, "rules": [{"type": "update"}]}],
            "a branch ruleset": [{**CREATE, "target": "branch"}],
        }
        for name, rulesets in broken.items():
            with self.subTest(name):
                self.refused("v0.2.0", "no active tag ruleset restricts creating refs/tags/v0.2.0", FakeApi(rulesets))

    def test_anyone_but_owners_in_the_bypass_list_is_refused(self):
        self.origin.annotated("v0.2.0", self.origin.main2)
        for actor in ("RepositoryRole", "Team", "Integration", "DeployKey"):
            with self.subTest(actor):
                bypass = CREATE["bypass_actors"] + [{"actor_id": 5, "actor_type": actor, "bypass_mode": "always"}]
                self.refused("v0.2.0", f"also bypassed by {actor}", FakeApi([{**CREATE, "bypass_actors": bypass}]))

    def test_a_hidden_bypass_list_is_refused_not_assumed(self):
        # What the workflow's own GITHUB_TOKEN (or no token) sees: no bypass_actors at all.
        self.origin.annotated("v0.2.0", self.origin.main2)
        hidden = {k: v for k, v in CREATE.items() if k != "bypass_actors"}
        self.refused("v0.2.0", "RULESET_READ_TOKEN must have Administration: read-only", FakeApi([hidden]))

    def test_no_bypass_at_all_is_stricter_and_passes(self):
        self.origin.annotated("v0.2.0", self.origin.main2)
        self.assertEqual(self.verify("v0.2.0", FakeApi([{**CREATE, "bypass_actors": []}]))["ruleset"], CREATE["name"])

    def test_covering_patterns(self):
        ruleset = {"conditions": {"ref_name": {"include": ["~ALL"], "exclude": []}}}
        self.assertTrue(vt.covers(ruleset, "refs/tags/v1.0.0"))
        self.assertFalse(vt.covers({"conditions": {}}, "refs/tags/v1.0.0"))


class Main(unittest.TestCase):
    def test_without_the_ruleset_token_it_fails_and_says_why(self):
        with tempfile.TemporaryDirectory() as tmp:
            origin = Repo(Path(tmp))
            origin.annotated("v0.2.0", origin.main2)
            out = Path(tmp) / "github_output"
            env = {"GITHUB_REPOSITORY": REPO, "GH_TOKEN": "", "RULESET_READ_TOKEN": "", "GITHUB_OUTPUT": str(out)}
            with unittest.mock.patch.dict("os.environ", env), unittest.mock.patch("builtins.print") as printed:
                self.assertEqual(vt.main(["v0.2.0", "--remote", origin.url]), 1)
            self.assertIn("RULESET_READ_TOKEN is not set", printed.call_args[0][0])
            self.assertFalse(out.exists())

    def test_a_trusted_tag_writes_its_ids_for_later_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            origin = Repo(Path(tmp))
            origin.annotated("v0.2.0", origin.main2)
            out = Path(tmp) / "github_output"
            env = {"GITHUB_REPOSITORY": REPO, "GITHUB_OUTPUT": str(out)}
            with (
                unittest.mock.patch.dict("os.environ", env),
                unittest.mock.patch.object(vt, "github_api", lambda base, tokens: FakeApi()),
                unittest.mock.patch("builtins.print") as printed,
            ):
                self.assertEqual(vt.main(["v0.2.0", "--remote", origin.url]), 0)
            self.assertIn("signature unsigned (not required yet", printed.call_args[0][0])
            lines = dict(line.split("=", 1) for line in out.read_text().splitlines())
            self.assertEqual(lines["commit"], origin.main2)
            self.assertEqual(lines["tag_object"], origin.git("rev-parse", "refs/tags/v0.2.0"))

    def test_the_ruleset_file_in_this_repository_passes(self):
        # What setup-org.sh applies, read back the way GitHub answers an admin-read token.
        applied = json.loads((Path(__file__).resolve().parents[1] / "github" / "ruleset-release-tags-create.json").read_text())
        applied |= {"id": 7}
        tag = vt.Tag("v1.0.0", "0" * 40, "1" * 40, "")
        self.assertEqual(vt.ruleset(FakeApi([applied]), REPO, tag), "release-tags-create")


if __name__ == "__main__":
    unittest.main()
