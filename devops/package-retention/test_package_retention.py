"""Unit tests of the package retention plan (no containers, no network, standard library only).

    python3 -m unittest discover -s devops/package-retention -p 'test_*.py'

The throwaway-stack test (real SeaweedFS, real Backend schema) is test-stack.sh.
"""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import github_stub  # noqa: E402
import package_retention as pr  # noqa: E402

A = "3f2b9c1e-8a4d-4e6f-9b2a-7c5d1e0f4a6b"
B = "0b5e6a52-1d4f-4c1b-8f3e-2a9d7c6b5e41"
EVENT = "9d8c7b6a-5f4e-4d3c-8b2a-1f0e9d8c7b6a"


def key(skill: str, version: int, platform: str = "claude_code") -> str:
    return f"{skill}/{version}/{platform}/package.zip"


def record(
    skill: str, versions: dict[int, tuple], platforms=("claude_code", "codex"), taken_down=False, status="active"
) -> pr.SkillRecord:
    rec = pr.SkillRecord(taken_down=taken_down)
    for v, (ok, used) in versions.items():
        rec.versions[v] = pr.Version(ok, used)
        for p in platforms:
            rec.packages.append(pr.PackageRow(v, p, key(skill, v, p), status))
    return rec


def mark(rec: pr.SkillRecord, versions, due=True, status="pending_deletion") -> pr.SkillRecord:
    """As Backend's mark_pending_deletion (and the grace period over when due): these versions' rows."""
    rec.packages = [
        pr.PackageRow(p.version, p.platform, p.storage_key, status, f"id-{p.storage_key}", due and status != "deleted")
        if p.version in versions
        else p
        for p in rec.packages
    ]
    return rec


def objects(skill: str, versions, platforms=("claude_code", "codex")) -> list[str]:
    return [key(skill, v, p) for v in versions for p in platforms]


def ok(n: int, in_use=()) -> dict[int, tuple]:
    return {v: (True, v in in_use) for v in range(1, n + 1)}


def takedown(skill: str) -> dict[str, pr.Takedown]:
    return {skill: pr.Takedown(EVENT, skill, f"ledger/2026/12/{EVENT}.json")}


class Retention(unittest.TestCase):
    def test_five_versions_delete_nothing(self):
        p = pr.plan(objects(A, range(1, 6)), {}, {A: record(A, ok(5))})
        self.assertEqual(p.rule, {})
        self.assertEqual(p.held, [])

    def test_version_6_removes_version_1_on_every_platform(self):
        p = pr.plan(objects(A, range(1, 7)), {}, {A: record(A, ok(6))})
        self.assertEqual(p.rule, {key(A, 1): "retention", key(A, 1, "codex"): "retention"})

    def test_versions_are_numbers_not_text(self):
        p = pr.plan(objects(A, range(1, 11)), {}, {A: record(A, ok(10))})
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.rule}), [1, 2, 3, 4, 5])

    def test_a_version_in_use_is_kept(self):
        p = pr.plan(objects(A, range(1, 8)), {}, {A: record(A, ok(7, in_use={1}))})
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.rule}), [2])

    def test_an_unsuccessful_version_is_neither_counted_nor_deleted(self):
        versions = ok(7)
        versions[7] = (False, False)
        p = pr.plan(objects(A, range(1, 8)), {}, {A: record(A, versions)})
        # successful: 1..6, the 5 highest are 2..6 -> 1 goes; 7 (failed) stays.
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.rule}), [1])

    def test_skills_are_independent(self):
        p = pr.plan(objects(A, range(1, 7)) + objects(B, range(1, 6)), {}, {A: record(A, ok(6)), B: record(B, ok(5))})
        self.assertTrue(all(k.startswith(A) for k in p.rule))

    def test_incomplete_metadata_holds_that_skill_only(self):
        versions = ok(7)
        versions[3] = (None, False)
        p = pr.plan(
            objects(A, range(1, 8)) + objects(B, range(1, 7)), {}, {A: record(A, versions), B: record(B, ok(6))}
        )
        self.assertEqual([h["reason"] for h in p.held], ["retention_metadata_incomplete"])
        self.assertTrue(p.rule and all(k.startswith(B) for k in p.rule))

    def test_in_use_unknown_holds(self):
        versions = ok(7)
        versions[1] = (True, None)
        p = pr.plan(objects(A, range(1, 8)), {}, {A: record(A, versions)})
        self.assertEqual(p.rule, {})
        self.assertEqual(p.held[0]["versions"], [1])

    def test_a_storage_key_that_is_not_the_final_key_holds(self):
        rec = record(A, ok(6))
        rec.packages[0] = pr.PackageRow(1, "claude_code", "some/other/key/package.zip", "active")
        p = pr.plan(objects(A, range(1, 7)), {}, {A: rec})
        self.assertEqual(p.rule, {})
        self.assertEqual(p.held[0]["reason"], "package_row_not_understood")

    def test_another_platform_keeps_its_version_whole(self):
        rec = record(A, ok(7))
        rec.packages.append(pr.PackageRow(1, "chatgpt", key(A, 1, "chatgpt"), "active"))
        p = pr.plan(objects(A, range(1, 8)) + [key(A, 1, "chatgpt")], {}, {A: rec})
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.rule}), [2])
        self.assertNotIn(key(A, 1, "chatgpt"), p.rule)

    def test_an_object_on_another_platform_without_a_row_keeps_its_version(self):
        p = pr.plan(objects(A, range(1, 7)) + [key(A, 1, "generic")], {}, {A: record(A, ok(6))})
        self.assertEqual(p.rule, {})

    def test_the_rule_ignores_deletion_status(self):
        # It checks Backend's marks, so a version Backend marked must still be one the rule removes.
        rec = mark(record(A, ok(6)), {1})
        p = pr.plan(objects(A, range(1, 7)), {}, {A: rec})
        self.assertEqual(p.rule, {key(A, 1): "retention", key(A, 1, "codex"): "retention"})

    def test_objects_without_database_rows_are_kept(self):
        p = pr.plan(objects(A, range(1, 9)), {}, {A: record(A, ok(6))})
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.rule}), [1])
        self.assertEqual(p.notes[0]["reason"], "versions_without_database_row")
        self.assertEqual(p.notes[0]["versions"], [7, 8])

    def test_a_skill_unknown_to_the_database_is_kept(self):
        p = pr.plan(objects(A, range(1, 9)), {}, {})
        self.assertEqual(p.rule, {})
        self.assertEqual(p.notes[0]["reason"], "no_database_record")

    def test_keys_that_are_not_package_keys_are_never_touched(self):
        odd = [
            "README",
            f"{A.upper()}/1/claude_code/package.zip",
            f"{A}/01/codex/package.zip",
            f"{A}/2147483648/codex/package.zip",
            f"{A}/1/claude_code/package.zip.tmp",
            # Backend's provisional compile key: <project_id>/<compilation_id>/<checksum>/package.zip
            f"{B}/{A}/{'a' * 64}/package.zip",
        ]
        p = pr.plan(
            odd + objects(A, range(1, 8)), takedown(B), {A: record(A, ok(7)), B: record(B, {}, taken_down=True)}
        )
        self.assertFalse(set(odd) & set(p.rule))


class Takedowns(unittest.TestCase):
    def test_a_takedown_removes_every_version_and_platform_even_in_use(self):
        rec = record(A, ok(3, in_use={3}), taken_down=True)
        p = pr.plan(objects(A, range(1, 4)), takedown(A), {A: rec})
        self.assertEqual(p.rule, {k: "takedown" for k in objects(A, range(1, 4))})
        self.assertEqual(p.held, [])

    def test_a_takedown_does_not_need_complete_metadata(self):
        rec = record(A, {1: (None, None), 2: (True, None)}, taken_down=True)
        p = pr.plan(objects(A, [1, 2]), takedown(A), {A: rec})
        self.assertEqual(len(p.rule), 4)

    def test_a_ledger_takedown_the_database_lost_still_deletes_and_is_held(self):
        p = pr.plan(objects(A, range(1, 4)), takedown(A), {A: record(A, ok(3))})
        self.assertEqual(len(p.rule), 6)
        self.assertEqual([h["reason"] for h in p.held], ["takedown_not_in_database"])

    def test_a_database_takedown_without_a_ledger_event_is_held_not_acted_on(self):
        p = pr.plan(objects(A, range(1, 7)), {}, {A: record(A, ok(6), taken_down=True)})
        self.assertEqual([h["reason"] for h in p.held], ["takedown_without_ledger_event"])
        self.assertEqual(set(p.rule.values()), {"retention"})  # retention only: version 1

    def test_keys_a_takedown_cannot_delete_are_held(self):
        rec = record(A, ok(2), taken_down=True)
        p = pr.plan(objects(A, [1, 2]) + [key(A, 2, "chatgpt")], takedown(A), {A: rec})
        self.assertNotIn(key(A, 2, "chatgpt"), p.rule)
        self.assertEqual(p.held[0]["reason"], "takedown_left_other_keys")


class BackendMarks(unittest.TestCase):
    def test_nothing_is_deleted_until_backend_marks_it(self):
        p = pr.plan(objects(A, range(1, 7)), {}, {A: record(A, ok(6))})
        self.assertEqual(p.deletes, {})
        self.assertEqual(p.waiting, {key(A, 1): "retention", key(A, 1, "codex"): "retention"})

    def test_marked_within_the_grace_period_waits(self):
        p = pr.plan(objects(A, range(1, 7)), {}, {A: mark(record(A, ok(6)), {1}, due=False)})
        self.assertEqual(p.deletes, {})
        self.assertEqual(len(p.waiting), 2)

    def test_marked_and_due_is_deleted_with_its_row_id(self):
        p = pr.plan(objects(A, range(1, 7)), {}, {A: mark(record(A, ok(6)), {1})})
        self.assertEqual(p.deletes, {key(A, 1): "retention", key(A, 1, "codex"): "retention"})
        self.assertEqual(p.ids[key(A, 1)], f"id-{key(A, 1)}")
        self.assertEqual((p.waiting, p.held), ({}, []))

    def test_a_marked_version_the_rule_keeps_is_held_not_deleted(self):
        # Backend marked version 3, which is among the 5 highest: the rule keeps it.
        p = pr.plan(objects(A, range(1, 7)), {}, {A: mark(record(A, ok(6)), {3})})
        self.assertNotIn(key(A, 3), p.deletes)
        self.assertEqual([h["reason"] for h in p.held], ["marked_but_rule_keeps"])
        self.assertEqual(p.held[0]["keys"], [key(A, 3), key(A, 3, "codex")])

    def test_a_marked_version_now_in_use_is_held(self):
        p = pr.plan(objects(A, range(1, 7)), {}, {A: mark(record(A, ok(6, in_use={1})), {1})})
        self.assertEqual(p.deletes, {})
        self.assertEqual(p.held[0]["reason"], "marked_but_rule_keeps")

    def test_a_marked_skill_with_incomplete_metadata_is_held_not_deleted(self):
        versions = ok(7)
        versions[4] = (None, False)
        p = pr.plan(objects(A, range(1, 8)), {}, {A: mark(record(A, versions), {1})})
        self.assertEqual(p.deletes, {})
        self.assertEqual(
            sorted(h["reason"] for h in p.held), ["marked_but_rule_keeps", "retention_metadata_incomplete"]
        )

    def test_a_marked_row_whose_object_is_gone_is_reported_absent(self):
        # An earlier run deleted the object, then could not report it.
        objs = [k for k in objects(A, range(1, 7)) if k != key(A, 1)]
        p = pr.plan(objs, {}, {A: mark(record(A, ok(6)), {1})})
        self.assertEqual(p.deletes, {key(A, 1, "codex"): "retention"})
        self.assertEqual(p.absent, [key(A, 1)])
        self.assertEqual(p.ids[key(A, 1)], f"id-{key(A, 1)}")

    def test_a_skill_with_no_objects_left_still_reports_absent_rows(self):
        p = pr.plan([], {}, {A: mark(record(A, ok(6)), {1})})
        self.assertEqual(p.absent, [key(A, 1), key(A, 1, "codex")])

    def test_a_row_with_a_wrong_storage_key_is_never_reported(self):
        rec = mark(record(A, ok(6)), {1})
        rec.packages[0] = pr.PackageRow(1, "claude_code", "x/1/claude_code/package.zip", "pending_deletion", "i", True)
        p = pr.plan(objects(A, range(2, 7)), {}, {A: rec})
        self.assertNotIn("x/1/claude_code/package.zip", p.absent)
        self.assertEqual(p.held[0]["reason"], "package_row_not_understood")

    def test_a_marked_takedown_is_deleted_every_version(self):
        rec = mark(record(A, ok(3, in_use={3}), taken_down=True), {1, 2, 3})
        p = pr.plan(objects(A, range(1, 4)), takedown(A), {A: rec})
        self.assertEqual(p.deletes, {k: "takedown" for k in objects(A, range(1, 4))})

    def test_an_unmarked_takedown_waits(self):
        p = pr.plan(objects(A, range(1, 4)), takedown(A), {A: record(A, ok(3), taken_down=True)})
        self.assertEqual(p.deletes, {})
        self.assertEqual(set(p.waiting.values()), {"takedown"})

    def test_the_object_of_a_deleted_row_is_kept_and_noted(self):
        p = pr.plan(objects(A, range(1, 7)), {}, {A: mark(record(A, ok(6)), {1}, status="deleted")})
        self.assertNotIn(key(A, 1), p.deletes)
        self.assertEqual(p.notes[0]["reason"], "object_of_deleted_row")


class Recheck(unittest.TestCase):
    def test_only_keys_both_plans_agree_on(self):
        ids = {"a": "1", "b": "2", "c": "3", "d": "4"}
        first = pr.Plan(deletes={"a": "retention", "b": "retention", "c": "takedown", "d": "retention"}, ids=ids)
        second = pr.Plan(deletes={"a": "retention", "c": "retention", "d": "retention"}, ids=ids | {"d": "other"})
        keep, absent, dropped = pr.recheck(first, second)
        self.assertEqual(keep, {"a": "retention"})
        self.assertEqual(dropped, ["b", "c", "d"])

    def test_absent_keys_must_be_absent_in_both(self):
        first = pr.Plan(absent=["a", "b"], ids={"a": "1", "b": "2"})
        second = pr.Plan(absent=["a"], ids={"a": "1"})
        self.assertEqual(pr.recheck(first, second)[1:], (["a"], ["b"]))

    def test_a_version_put_in_use_between_the_reads_is_not_deleted(self):
        objs = objects(A, range(1, 7))
        first = pr.plan(objs, {}, {A: mark(record(A, ok(6)), {1})})
        second = pr.plan(objs, {}, {A: mark(record(A, ok(6, in_use={1})), {1})})
        self.assertEqual(pr.recheck(first, second)[0], {})


class FakeS3:
    def __init__(self, keys, fail=()):
        self.keys, self.fail, self.deleted = set(keys), set(fail), []

    def delete_object(self, Bucket, Key):  # noqa: N803 - boto3's names
        assert Bucket == pr.PACKAGES_BUCKET
        if Key in self.fail:
            raise RuntimeError("boom")
        self.deleted.append(Key)
        self.keys.discard(Key)

    def list_objects_v2(self, Bucket, Prefix, MaxKeys):  # noqa: N803
        return {"Contents": [{"Key": k} for k in sorted(self.keys) if k.startswith(Prefix)]}


class FakeReporter:
    def __init__(self, broken=0, refuse=()):
        self.calls, self.broken, self.refuse = [], broken, set(refuse)

    def report(self, package_id, attempt_id, result):
        self.calls.append((package_id, attempt_id, result))
        if package_id in self.refuse:
            raise RuntimeError("Package is not pending deletion\nCONTEXT: ...")
        return "deleted" if result == "deleted" else "pending_deletion"


class DeleteAndReport(unittest.TestCase):
    def setUp(self):
        patcher = unittest.mock.patch.object(pr, "log", lambda *a, **k: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_each_attempt_is_reported_with_its_own_attempt_id(self):
        s3 = FakeS3(["k1", "k2", "k3"], fail={"k2"})
        rep = FakeReporter()
        out = pr.delete_and_report(
            s3, rep, {"k1": "retention", "k2": "retention"}, ["k9"], {"k1": "i1", "k2": "i2", "k9": "i9"}
        )
        self.assertEqual([(c[0], c[2]) for c in rep.calls], [("i1", "deleted"), ("i2", "failed"), ("i9", "deleted")])
        self.assertEqual(len({c[1] for c in rep.calls}), 3)
        for call in rep.calls:
            self.assertEqual(str(uuid.UUID(call[1])), call[1])
        self.assertEqual((out["deleted"], out["failed"], out["reported"]), (1, 1, 3))
        self.assertEqual(out["problems"], ["k2"])
        self.assertEqual(s3.keys, {"k2", "k3"})  # k3 was not planned: untouched

    def test_a_refused_report_is_a_problem_and_the_rest_go_on(self):
        rep = FakeReporter(refuse={"i1"})
        out = pr.delete_and_report(
            FakeS3(["k1", "k2"]), rep, {"k1": "retention", "k2": "retention"}, [], {"k1": "i1", "k2": "i2"}
        )
        self.assertEqual((out["deleted"], out["reported"], out["problems"]), (2, 1, ["k1"]))

    def test_an_absent_key_that_came_back_is_not_reported(self):
        rep = FakeReporter()
        out = pr.delete_and_report(FakeS3(["k9"]), rep, {}, ["k9"], {"k9": "i9"})
        self.assertEqual((rep.calls, out["problems"]), ([], ["k9"]))


class Reporter(unittest.TestCase):
    def test_a_broken_connection_resends_the_same_attempt_id(self):
        import types

        sent = []

        class Conn:
            def __init__(self, fail):
                self.fail = fail

            def transaction(self):
                import contextlib

                return contextlib.nullcontext()

            def execute(self, sql, args):
                sent.append(args)
                if self.fail:
                    raise FakeOperationalError("server closed the connection")
                return types.SimpleNamespace(fetchone=lambda: ("deleted",))

            def close(self):
                pass

        class FakeOperationalError(Exception):
            pass

        conns = iter([Conn(True), Conn(False)])
        fake = types.SimpleNamespace(OperationalError=FakeOperationalError)
        rep = pr.Reporter("postgresql://unused")
        with (
            unittest.mock.patch.dict(sys.modules, {"psycopg": fake}),
            unittest.mock.patch.object(pr.Reporter, "_connect", lambda self: next(conns)),
            unittest.mock.patch.object(pr.time, "sleep"),
        ):
            self.assertEqual(rep.report("i1", "a1", "deleted"), "deleted")
        self.assertEqual(sent, [("i1", "a1", "deleted"), ("i1", "a1", "deleted")])


class FunctionState(unittest.TestCase):
    def state(self, exists, can):
        import contextlib
        import types

        conn = types.SimpleNamespace(
            read_only=None, execute=lambda sql, args: types.SimpleNamespace(fetchone=lambda: (exists, can))
        )
        fake = types.SimpleNamespace(connect=lambda *a, **k: contextlib.nullcontext(conn))
        with (
            unittest.mock.patch.dict(sys.modules, {"psycopg": fake}),
            unittest.mock.patch.dict("os.environ", {"DATABASE_URL": "postgresql://unused"}),
        ):
            return pr.report_function_state()

    def test_the_three_states(self):
        self.assertEqual(self.state(False, False), "missing")
        self.assertEqual(self.state(True, False), "not_granted")
        self.assertEqual(self.state(True, True), "ok")


APPROVED = "50424655609"  # a GitHub Actions run id's shape
VERIFIED = {
    "run_id": APPROVED,
    "workflow": pr.APPROVAL_WORKFLOW,
    "conclusion": "success",
    "head_sha": "a" * 40,
    "on_branch": "DevOps",
    "run_url": f"https://github.com/{pr.APPROVAL_REPO}/actions/runs/{APPROVED}",
}


class RunBase(unittest.TestCase):
    """By default the run is approved (and GitHub verifies it) and Backend's TTL is 900 s (the file
    package-retention-backend-settings writes). No test here reaches the network."""

    def setUp(self):
        env = unittest.mock.patch.dict("os.environ", {pr.APPROVAL_ENV: APPROVED})
        env.start()
        self.addCleanup(env.stop)
        self.verified_ids = []

        def verify(run_id, get=None):
            self.verified_ids.append(run_id)
            return dict(VERIFIED, run_id=run_id)

        self.verify = unittest.mock.patch.object(pr, "verify_approval", verify)
        self.verify.start()
        self.addCleanup(self.verify.stop)
        self.ttl = unittest.mock.patch.object(pr, "backend_ttl", lambda env=None: 900)
        self.ttl.start()
        self.addCleanup(self.ttl.stop)

    def run_job(self, apply, db, objs, reporter=None, max_deletes=1000, function="ok", read_database=None):
        s3 = FakeS3(objs)
        reporter = reporter or FakeReporter()
        lines = []
        s3_opened = []
        state_checked = []

        def s3_client():
            s3_opened.append(True)
            return s3

        def report_function_state():
            state_checked.append(True)
            return function

        with unittest.mock.patch.multiple(
            pr,
            report_function_state=report_function_state,
            s3_client=s3_client,
            list_keys=lambda _s3, _bucket, prefix="": sorted(s3.keys),
            read_takedowns=lambda _s3: {},
            read_database=read_database or (lambda _grace: db),
            Reporter=lambda _url: types_ns(reporter),
            log=lambda what, **f: lines.append({"what": what, **f}),
        ):
            code = pr.run(apply, max_deletes)
        self.s3_opened = bool(s3_opened)
        self.state_checked = bool(state_checked)
        return code, s3, reporter, lines


class Run(RunBase):
    def test_without_the_function_the_run_skips_cleanly(self):
        # A Backend without #146: exit 0, one line, no bucket or ledger read, nothing deleted or reported.
        for apply in (False, True):
            with self.subTest(apply=apply):
                db = {A: mark(record(A, ok(6)), {1})}
                code, s3, rep, lines = self.run_job(apply, db, objects(A, range(1, 7)), function="missing")
                self.assertEqual((code, s3.deleted, rep.calls, self.s3_opened), (0, [], [], False))
                self.assertEqual([line["what"] for line in lines], ["start", "skipped"])
                self.assertEqual(lines[0]["grace_seconds"], 1200)
                self.assertEqual(lines[1]["detail"], "report_package_deletion not installed, skipping")

    def test_a_function_without_the_grant_still_exits_1(self):
        def refused(_grace):
            raise pr.InputError("this role cannot execute public.report_package_deletion(uuid, uuid, text)")

        db = {A: mark(record(A, ok(6)), {1})}
        code, s3, rep, lines = self.run_job(
            True, db, objects(A, range(1, 7)), function="not_granted", read_database=refused
        )
        self.assertEqual((code, s3.deleted, rep.calls), (1, [], []))
        self.assertNotIn("skipped", [line["what"] for line in lines])
        self.assertEqual(lines[-1]["what"], "summary")
        self.assertTrue(lines[-1]["nothing_deleted"])

    def test_an_unreadable_database_exits_1_not_skip(self):
        def down():
            raise pr.InputError("connection refused")

        with unittest.mock.patch.object(pr, "report_function_state", down):
            lines = []
            with unittest.mock.patch.object(pr, "log", lambda what, **f: lines.append(what)):
                self.assertEqual(pr.run(True, 1000), 1)
        self.assertEqual(lines, ["start", "input_error", "summary"])

    def test_the_first_line_is_the_effective_grace(self):
        with unittest.mock.patch.dict("os.environ", {pr.PRESIGN_TTL_ENV: "1800", pr.GRACE_MARGIN_ENV: "120"}):
            seen = []

            def read_database(grace):
                seen.append(grace)
                return {A: mark(record(A, ok(6)), {1})}

            code, _s3, _rep, lines = self.run_job(False, {}, objects(A, range(1, 7)), read_database=read_database)
        self.assertEqual(code, 0)
        self.assertEqual(seen, [1920])
        start = lines[0]
        self.assertEqual(
            {k: start[k] for k in ("what", "grace_seconds", "grace", "presign_ttl_seconds", "grace_margin_seconds")},
            {
                "what": "start",
                "grace_seconds": 1920,
                "grace": "0:32:00",
                "presign_ttl_seconds": 1800,
                "grace_margin_seconds": 120,
            },
        )

    def test_invalid_grace_settings_fail_closed(self):
        # Nothing read (not even the function check), nothing deleted or reported: exit 1.
        for env in ({pr.GRACE_MARGIN_ENV: "0"}, {pr.PRESIGN_TTL_ENV: "-900"}, {pr.PRESIGN_TTL_ENV: "300"}):
            with self.subTest(env), unittest.mock.patch.dict("os.environ", env):
                code, s3, rep, lines = self.run_job(True, {A: mark(record(A, ok(6)), {1})}, objects(A, range(1, 7)))
                self.assertEqual(
                    (code, s3.deleted, rep.calls, self.s3_opened, self.state_checked), (1, [], [], False, False)
                )
                self.assertEqual([line["what"] for line in lines], ["config_error", "summary"])
                self.assertTrue(lines[-1]["nothing_deleted"])

    def test_a_dry_run_deletes_and_reports_nothing(self):
        code, s3, rep, lines = self.run_job(False, {A: mark(record(A, ok(6)), {1})}, objects(A, range(1, 7)))
        self.assertEqual((code, s3.deleted, rep.calls), (0, [], []))
        self.assertEqual(sum(1 for line in lines if line["what"] == "would_delete"), 2)

    def test_apply_deletes_and_reports_only_marked_keys(self):
        db = {A: mark(record(A, ok(7)), {1})}  # the rule removes 1 and 2; Backend marked 1
        code, s3, rep, lines = self.run_job(True, db, objects(A, range(1, 8)))
        self.assertEqual(code, 0)
        self.assertEqual(sorted(s3.deleted), [key(A, 1), key(A, 1, "codex")])
        self.assertEqual([c[2] for c in rep.calls], ["deleted", "deleted"])
        self.assertEqual(
            sorted(line["key"] for line in lines if line["what"] == "waiting"), [key(A, 2), key(A, 2, "codex")]
        )

    def test_the_cap_refuses_before_any_delete_or_report(self):
        code, s3, rep, _ = self.run_job(True, {A: mark(record(A, ok(6)), {1})}, objects(A, range(1, 7)), max_deletes=1)
        self.assertEqual((code, s3.deleted, rep.calls), (1, [], []))

    def test_a_failed_report_exits_1(self):
        db = {A: mark(record(A, ok(6)), {1})}
        code, *_ = self.run_job(True, db, objects(A, range(1, 7)), reporter=FakeReporter(refuse={f"id-{key(A, 1)}"}))
        self.assertEqual(code, 1)


class DeletionGuards(RunBase):
    """Yousef's review of #162: --apply needs the approval and a grace of at least Backend's TTL + 300 s."""

    DB = staticmethod(lambda: {A: mark(record(A, ok(6)), {1})})

    def refused(self, lines, what):
        self.assertEqual([line["what"] for line in lines], ["start", what, "summary"])
        self.assertEqual((lines[-1]["exit_code"], lines[-1]["nothing_deleted"]), (1, True))
        # Refused before anything was read.
        self.assertEqual((self.s3_opened, self.state_checked), (False, False))

    def test_apply_alone_never_deletes(self):
        for value in (None, ""):
            with self.subTest(value=value), unittest.mock.patch.dict("os.environ", {}):
                if value is None:
                    del os.environ[pr.APPROVAL_ENV]
                else:
                    os.environ[pr.APPROVAL_ENV] = value
                code, s3, rep, lines = self.run_job(True, self.DB(), objects(A, range(1, 7)))
                self.assertEqual((code, s3.deleted, rep.calls), (1, [], []))
                self.refused(lines, "delete_not_approved")
                self.assertIn("PACKAGE_RETENTION_DELETE_APPROVED is not set", lines[1]["detail"])
                self.assertIsNone(lines[0]["delete_approved"])

    def test_the_approval_is_a_run_id_and_is_logged(self):
        code, s3, _rep, lines = self.run_job(True, self.DB(), objects(A, range(1, 7)))
        self.assertEqual((code, len(s3.deleted)), (0, 2))
        self.assertEqual((lines[0]["delete_approved"], lines[0]["backend_ttl_seconds"]), (APPROVED, 900))

    def test_an_approval_that_is_not_a_run_id_is_a_config_error(self):
        for value in ("true", "yes", "1 ", "0", "-5", "12a", "run 123", "1" * 21):
            with self.subTest(value), unittest.mock.patch.dict("os.environ", {pr.APPROVAL_ENV: value}):
                for apply in (True, False):
                    code, s3, _rep, lines = self.run_job(apply, self.DB(), objects(A, range(1, 7)))
                    self.assertEqual((code, s3.deleted), (1, []))
                    self.assertEqual([line["what"] for line in lines], ["config_error", "summary"])

    def test_a_dry_run_needs_no_approval_and_says_nothing_of_it(self):
        with unittest.mock.patch.dict("os.environ", {}):
            del os.environ[pr.APPROVAL_ENV]
            code, s3, _rep, lines = self.run_job(False, self.DB(), objects(A, range(1, 7)))
        self.assertEqual((code, s3.deleted), (0, []))
        self.assertNotIn("delete_not_approved", [line["what"] for line in lines])
        self.assertEqual(sum(1 for line in lines if line["what"] == "would_delete"), 2)

    def unreadable(self, env=None):
        raise pr.InputError("/backend-settings/backend-settings.json is missing: package-retention-backend-settings")

    def test_an_unreadable_ttl_fails_closed_with_apply(self):
        with unittest.mock.patch.object(pr, "backend_ttl", self.unreadable):
            code, s3, rep, lines = self.run_job(True, self.DB(), objects(A, range(1, 7)))
        self.assertEqual((code, s3.deleted, rep.calls), (1, [], []))
        self.refused(lines, "backend_ttl_unreadable")
        self.assertIsNone(lines[0]["backend_ttl_seconds"])
        self.assertIn("is missing", lines[1]["detail"])

    def test_an_unreadable_ttl_only_warns_in_a_dry_run(self):
        with unittest.mock.patch.object(pr, "backend_ttl", self.unreadable):
            code, s3, _rep, lines = self.run_job(False, self.DB(), objects(A, range(1, 7)))
        self.assertEqual((code, s3.deleted), (0, []))
        warning = [line for line in lines if line["what"] == "backend_ttl_unreadable"]
        self.assertEqual(len(warning), 1)
        self.assertTrue(warning[0]["warning"])
        self.assertEqual(sum(1 for line in lines if line["what"] == "would_delete"), 2)

    def test_a_grace_under_backends_ttl_plus_300_refuses_apply(self):
        # Default grace 900 + 300 = 1200. Backend's TTL 901 needs 1201; 1800 needs 2100.
        for ttl in (901, 1800):
            with self.subTest(ttl), unittest.mock.patch.object(pr, "backend_ttl", lambda env=None, t=ttl: t):
                code, s3, rep, lines = self.run_job(True, self.DB(), objects(A, range(1, 7)))
                self.assertEqual((code, s3.deleted, rep.calls), (1, [], []))
                self.refused(lines, "grace_under_backend_ttl")
                self.assertEqual(
                    (lines[1]["grace_seconds"], lines[1]["backend_ttl_seconds"], lines[1]["needed_seconds"]),
                    (1200, ttl, ttl + 300),
                )

    def test_a_grace_of_exactly_backends_ttl_plus_300_deletes(self):
        env = {pr.PRESIGN_TTL_ENV: "1800", pr.GRACE_MARGIN_ENV: "300"}
        with (
            unittest.mock.patch.object(pr, "backend_ttl", lambda env=None: 1800),
            unittest.mock.patch.dict("os.environ", env),
        ):
            code, s3, _rep, lines = self.run_job(True, self.DB(), objects(A, range(1, 7)))
        self.assertEqual((code, len(s3.deleted)), (0, 2))
        self.assertNotIn("grace_under_backend_ttl", [line["what"] for line in lines])

    def test_a_grace_under_backends_ttl_only_warns_in_a_dry_run(self):
        with unittest.mock.patch.object(pr, "backend_ttl", lambda env=None: 1800):
            code, _s3, _rep, lines = self.run_job(False, self.DB(), objects(A, range(1, 7)))
        self.assertEqual(code, 0)
        warning = [line for line in lines if line["what"] == "grace_under_backend_ttl"]
        self.assertEqual((len(warning), warning[0]["warning"]), (1, True))

    def test_every_problem_is_named_when_apply_refuses(self):
        with unittest.mock.patch.dict("os.environ", {}), unittest.mock.patch.object(pr, "backend_ttl", self.unreadable):
            del os.environ[pr.APPROVAL_ENV]
            code, *_rest, lines = self.run_job(True, self.DB(), objects(A, range(1, 7)))
        self.assertEqual(code, 1)
        self.assertEqual(
            [line["what"] for line in lines], ["start", "delete_not_approved", "backend_ttl_unreadable", "summary"]
        )


class ApprovalGuard(RunBase):
    """Yousef's follow-up on #162: the approval's run is looked up; one that can't be verified never deletes."""

    DB = staticmethod(lambda: {A: mark(record(A, ok(6)), {1})})

    def unverified(self, run_id, get=None):
        self.verified_ids.append(run_id)
        raise pr.ApprovalError(f"run {run_id} did not pass: status 'completed', conclusion 'failure'")

    def test_a_verified_run_deletes_and_is_logged_on_the_start_line(self):
        code, s3, _rep, lines = self.run_job(True, self.DB(), objects(A, range(1, 7)))
        self.assertEqual((code, len(s3.deleted)), (0, 2))
        self.assertEqual(self.verified_ids, [APPROVED])
        self.assertEqual(lines[0]["delete_approval_verified"]["on_branch"], "DevOps")
        self.assertEqual(lines[0]["approval_api"], pr.GITHUB_API)

    def test_an_unverified_run_refuses_apply_before_anything_is_read(self):
        with unittest.mock.patch.object(pr, "verify_approval", self.unverified):
            code, s3, rep, lines = self.run_job(True, self.DB(), objects(A, range(1, 7)))
        self.assertEqual((code, s3.deleted, rep.calls), (1, [], []))
        self.assertEqual([line["what"] for line in lines], ["start", "delete_approval_unverified", "summary"])
        self.assertEqual((self.s3_opened, self.state_checked), (False, False))
        self.assertEqual((lines[1]["run_id"], lines[-1]["nothing_deleted"]), (APPROVED, True))
        self.assertIn("conclusion 'failure'", lines[1]["detail"])
        self.assertIsNone(lines[0]["delete_approval_verified"])

    def test_an_unverified_run_only_warns_in_a_dry_run(self):
        with unittest.mock.patch.object(pr, "verify_approval", self.unverified):
            code, s3, _rep, lines = self.run_job(False, self.DB(), objects(A, range(1, 7)))
        self.assertEqual((code, s3.deleted), (0, []))
        warning = [line for line in lines if line["what"] == "delete_approval_unverified"]
        self.assertEqual((len(warning), warning[0]["warning"]), (1, True))
        self.assertEqual(sum(1 for line in lines if line["what"] == "would_delete"), 2)

    def test_without_an_approval_nothing_is_looked_up(self):
        with unittest.mock.patch.dict("os.environ", {}):
            del os.environ[pr.APPROVAL_ENV]
            for apply in (False, True):
                _code, _s3, _rep, lines = self.run_job(apply, self.DB(), objects(A, range(1, 7)))
                self.assertIsNone(lines[0]["approval_api"])
        self.assertEqual(self.verified_ids, [])

    def test_an_approval_that_is_not_a_run_id_is_never_looked_up(self):
        with unittest.mock.patch.dict("os.environ", {pr.APPROVAL_ENV: "yes"}):
            self.run_job(True, self.DB(), objects(A, range(1, 7)))
        self.assertEqual(self.verified_ids, [])


class VerifyApproval(unittest.TestCase):
    """verify_approval and github_get against github_stub.py on 127.0.0.1 (a real HTTP server, no internet)."""

    @classmethod
    def setUpClass(cls):
        cls.server = github_stub.serve()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.api = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        env = unittest.mock.patch.dict("os.environ", {pr.GITHUB_API_ENV: self.api})
        env.start()
        self.addCleanup(env.stop)
        github_stub.Handler.seen.clear()

    def refused(self, run_id, *fragments):
        with self.assertRaises(pr.ApprovalError) as caught:
            pr.verify_approval(str(run_id))
        for fragment in fragments:
            self.assertIn(fragment, str(caught.exception))
        return str(caught.exception)

    def test_a_passed_run_on_devops_is_verified(self):
        got = pr.verify_approval(str(github_stub.PASSED))
        self.assertEqual(
            {k: got[k] for k in ("run_id", "workflow", "conclusion", "head_sha", "on_branch")},
            {
                "run_id": str(github_stub.PASSED),
                "workflow": ".github/workflows/package-retention.yml",
                "conclusion": "success",
                "head_sha": github_stub.ON_DEVOPS,
                "on_branch": "DevOps",
            },
        )
        self.assertEqual(
            github_stub.Handler.seen,
            [
                f"/repos/SkillForge-app/SkillForge/actions/runs/{github_stub.PASSED}",
                f"/repos/SkillForge-app/SkillForge/compare/DevOps...{github_stub.ON_DEVOPS}",
            ],
        )

    def test_a_passed_run_on_main_only_is_verified(self):
        self.assertEqual(pr.verify_approval(str(github_stub.ON_MAIN_ONLY))["on_branch"], "main")

    def test_a_run_that_does_not_exist(self):
        self.refused(999, "there is no run 999 in SkillForge-app/SkillForge")

    def test_a_failed_run(self):
        self.refused(github_stub.FAILED, "did not pass", "'failure'")

    def test_a_run_still_in_progress(self):
        self.refused(github_stub.IN_PROGRESS, "did not pass", "'in_progress'")

    def test_another_workflow(self):
        self.refused(github_stub.OTHER_WORKFLOW, "'.github/workflows/ci.yml'", "not the shared retention integration")

    def test_a_head_commit_on_neither_branch(self):
        self.refused(github_stub.NOT_MERGED, "on neither DevOps nor main")
        self.assertEqual(sum(1 for p in github_stub.Handler.seen if "/compare/" in p), 2)

    def test_the_rate_limit(self):
        self.refused(github_stub.RATE_LIMITED, "rate limit", "HTTP 403", "2027-01-01T00:00:00+00:00")

    def test_an_answer_that_is_not_json(self):
        self.refused(github_stub.NOT_JSON, "is not JSON")

    def test_no_network(self):
        # A port nothing listens on: refused at once, as a missing route or DNS would be.
        server = github_stub.serve()
        port = server.server_address[1]
        server.server_close()
        with unittest.mock.patch.dict("os.environ", {pr.GITHUB_API_ENV: f"http://127.0.0.1:{port}"}):
            self.refused(github_stub.PASSED, "could not be reached")

    def test_an_answer_for_another_run_or_repository(self):
        other = dict(github_stub.RUNS[github_stub.PASSED], repository={"full_name": "someone/SkillForge"})
        for answer in (other, dict(github_stub.RUNS[github_stub.PASSED], id=5), ["not", "a", "run"]):
            with self.subTest(answer=str(answer)[:40]), self.assertRaises(pr.ApprovalError):
                pr.verify_approval(str(github_stub.PASSED), get=lambda _path, a=answer: a)

    def test_a_bad_head_commit(self):
        bad = dict(github_stub.RUNS[github_stub.PASSED], head_sha="../../evil")
        with self.assertRaises(pr.ApprovalError) as caught:
            pr.verify_approval(str(github_stub.PASSED), get=lambda _path: bad)
        self.assertIn("no head commit", str(caught.exception))

    def test_a_run_older_than_7_days(self):
        self.refused(github_stub.TOO_OLD, "8 days ago", "from the last 7 days")
        # Refused on its date, before any branch is compared.
        self.assertFalse(any("/compare/" in p for p in github_stub.Handler.seen))

    def test_a_run_created_in_the_future(self):
        self.refused(github_stub.IN_THE_FUTURE, "in the future")

    def test_a_run_without_a_date(self):
        self.refused(github_stub.UNDATED, "no created_at")

    def test_the_age_limit_is_7_days_at_the_edge(self):
        run = dict(github_stub.RUNS[github_stub.PASSED], created_at="2026-12-20T12:00:00Z")
        answers = {"run": run, "compare": {"status": "behind"}}

        def get(path):
            return answers["compare"] if "/compare/" in path else answers["run"]

        edge = datetime(2026, 12, 27, 12, 0, 0, tzinfo=UTC)  # exactly 7 days: still allowed
        got = pr.verify_approval(str(github_stub.PASSED), get=get, now=edge)
        self.assertEqual(got["created_at"], "2026-12-20T12:00:00+00:00")
        with self.assertRaises(pr.ApprovalError) as caught:
            pr.verify_approval(str(github_stub.PASSED), get=get, now=edge + timedelta(seconds=1))
        self.assertIn("from the last 7 days", str(caught.exception))
        for bad in ("yesterday", "2026-12-20T12:00:00", 12345, None):  # unparseable, naive, not a string, missing
            with self.subTest(created_at=bad), self.assertRaises(pr.ApprovalError) as caught:
                pr.verify_approval(str(github_stub.PASSED), get=lambda p, b=bad: dict(run, created_at=b)
                                   if "/compare/" not in p else answers["compare"], now=edge)
            self.assertIn("no created_at", str(caught.exception))

    def test_the_default_api_is_githubs(self):
        self.assertEqual(pr.github_api({}), "https://api.github.com")
        self.assertEqual(pr.github_api({pr.GITHUB_API_ENV: "http://stub:8080/"}), "http://stub:8080")


class BackendSettings(unittest.TestCase):
    """package-retention-backend-settings: Backend's TTL from Backend's code, into the file each run reads."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.file = str(Path(self.dir.name) / "backend-settings.json")
        self.env = {pr.BACKEND_SETTINGS_ENV: self.file}

    def answer(self, stdout="", code=0, stderr=""):
        done = subprocess.CompletedProcess([], code, stdout=stdout, stderr=stderr)
        return unittest.mock.patch.object(pr.subprocess, "run", lambda *a, **k: done)

    def test_the_probe_reads_backends_own_module(self):
        # A stand-in for Backend's tree: the probe imports backend.app.services.package_storage from the working
        # directory, as it does in Backend's image.
        root = Path(self.dir.name) / "tree"
        module = root / "backend" / "app" / "services"
        module.mkdir(parents=True)
        for d in (root / "backend", root / "backend" / "app", module):
            (d / "__init__.py").write_text("")
        (module / "package_storage.py").write_text("DOWNLOAD_TTL_SECONDS = 1234\n")
        cwd = os.getcwd()
        os.chdir(root)
        try:
            self.assertEqual(pr.probe_backend_ttl(), 1234)
            (module / "package_storage.py").write_text("OTHER = 1\n")
            with self.assertRaisesRegex(pr.InputError, "has no backend.app.services.package_storage"):
                pr.probe_backend_ttl()
        finally:
            os.chdir(cwd)

    def test_what_the_probe_refuses(self):
        cases = {
            "import failed": dict(code=1, stderr="ModuleNotFoundError: No module named 'backend'"),
            "None": dict(stdout="None\n"),
            "a float": dict(stdout="900.0\n"),
            "a bool": dict(stdout="True\n"),
            "zero": dict(stdout="0\n"),
            "nothing": dict(stdout=""),
        }
        for name, answer in cases.items():
            with self.subTest(name), self.answer(**answer), self.assertRaises(pr.InputError):
                pr.probe_backend_ttl()
        with self.answer(stdout="some warning\n900\n"):
            self.assertEqual(pr.probe_backend_ttl(), 900)

    def test_the_file_holds_the_ttl_and_each_run_reads_it(self):
        with self.answer(stdout="900\n"), unittest.mock.patch.object(pr, "log", lambda *a, **k: None):
            self.assertEqual(pr.main(["backend-settings", "--write", self.file]), 0)
        data = json.loads(Path(self.file).read_text())
        self.assertEqual((data["download_ttl_seconds"], data["source"]), (900, pr.BACKEND_TTL_SOURCE))
        self.assertEqual(pr.backend_ttl(self.env), 900)

    def test_an_unreadable_ttl_is_written_as_an_error_and_exits_0(self):
        with self.answer(code=1, stderr="boom"), unittest.mock.patch.object(pr, "log", lambda *a, **k: None):
            self.assertEqual(pr.write_backend_settings(self.file), 0)
        self.assertNotIn("download_ttl_seconds", json.loads(Path(self.file).read_text()))
        with self.assertRaisesRegex(pr.InputError, "could not be read when the stack came up"):
            pr.backend_ttl(self.env)

    def test_a_missing_or_bad_file_is_unreadable(self):
        with self.assertRaisesRegex(pr.InputError, "has not run"):
            pr.backend_ttl(self.env)
        for body in ("{", "[]", '{"download_ttl_seconds": true}', '{"download_ttl_seconds": "900"}',
                     '{"download_ttl_seconds": 0}', '{"download_ttl_seconds": -900}', '{"download_ttl_seconds": 900.0}',
                     '{}'):
            with self.subTest(body):
                Path(self.file).write_text(body)
                with self.assertRaises(pr.InputError):
                    pr.backend_ttl(self.env)


def types_ns(reporter):
    reporter.close = lambda: None
    return reporter


class Ledger(unittest.TestCase):
    def event(self, **change) -> tuple[str, bytes]:
        body = {
            "schema_version": 1,
            "event_id": EVENT,
            "action": "takedown",
            "skill_id": A,
            "spec_fingerprints": [],
            "package_checksums": [],
            "admin_id": B,
            "reason": "r",
            "created_at": "2026-12-13T10:00:00Z",
        } | change
        return f"ledger/2026/12/{EVENT}.json", json.dumps(body).encode()

    def test_a_backend_event_is_read(self):
        self.assertEqual(pr.parse_takedown(*self.event()).skill_id, A)

    def test_an_offset_of_zero_is_utc(self):
        self.assertEqual(pr.parse_takedown(*self.event(created_at="2026-12-13T10:00:00+00:00")).event_id, EVENT)

    def test_what_is_not_understood_is_refused(self):
        cases = {
            "schema": self.event(schema_version=2),
            "bool schema": self.event(schema_version=True),
            "action": self.event(action="restore"),
            "event id": self.event(event_id=B),
            "skill id": self.event(skill_id=A.upper()),
            "no skill": self.event(skill_id=None),
            "month": self.event(created_at="2026-11-30T23:59:59Z"),
            "not utc": self.event(created_at="2026-12-13T10:00:00+02:00"),
            "naive": self.event(created_at="2026-12-13T10:00:00"),
            "bad date": self.event(created_at="yesterday"),
            "bad key": ("ledger/2026/12/not-a-uuid.json", self.event()[1]),
            "outside ledger/": (f"other/2026/12/{EVENT}.json", self.event()[1]),
            "not json": (self.event()[0], b"{"),
            "not an object": (self.event()[0], b"[]"),
        }
        for name, (k, body) in cases.items():
            with self.subTest(name), self.assertRaises(pr.InputError):
                pr.parse_takedown(k, body)


class Schedule(unittest.TestCase):
    def test_apply_must_be_exactly_true_or_false(self):
        for value in ("True", "1", "yes", " true"):
            with self.subTest(value), unittest.mock.patch.dict("os.environ", {"PACKAGE_RETENTION_APPLY": value}):
                with self.assertRaises(SystemExit):
                    pr.schedule_settings()
        with unittest.mock.patch.dict("os.environ", {"PACKAGE_RETENTION_APPLY": "true"}):
            self.assertTrue(pr.schedule_settings()[1])
        with unittest.mock.patch.dict("os.environ", {}, clear=True):
            self.assertFalse(pr.schedule_settings()[1])

    def test_an_approval_that_is_not_a_run_id_refuses_to_start(self):
        env = {"PACKAGE_RETENTION_APPLY": "true", pr.APPROVAL_ENV: "yes"}
        with unittest.mock.patch.dict("os.environ", env, clear=True), self.assertRaises(SystemExit) as caught:
            pr.schedule_settings()
        self.assertIn("nothing was run", str(caught.exception))

    def test_apply_without_the_approval_starts_and_each_run_refuses(self):
        # The schedule itself starts (so `up` works); run() refuses each time (DeletionGuards).
        with unittest.mock.patch.dict("os.environ", {"PACKAGE_RETENTION_APPLY": "true"}, clear=True):
            self.assertTrue(pr.schedule_settings()[1])

    def test_invalid_grace_settings_refuse_to_start(self):
        for env in ({pr.GRACE_MARGIN_ENV: "0"}, {pr.PRESIGN_TTL_ENV: "abc"}):
            with self.subTest(env), unittest.mock.patch.dict("os.environ", env, clear=True):
                with self.assertRaises(SystemExit) as caught:
                    pr.schedule_settings()
                self.assertIn("nothing was run", str(caught.exception))


class GraceSettings(unittest.TestCase):
    def test_defaults_are_ttl_900_plus_margin_300(self):
        grace = pr.grace_from_env({})
        self.assertEqual((grace.presign_ttl, grace.margin, grace.seconds), (900, 300, 1200))
        self.assertEqual(grace.fields()["grace"], "0:20:00")
        self.assertEqual(pr.grace_from_env({pr.PRESIGN_TTL_ENV: "", pr.GRACE_MARGIN_ENV: " "}).seconds, 1200)

    def test_both_come_from_the_environment(self):
        env = {pr.PRESIGN_TTL_ENV: "3600", pr.GRACE_MARGIN_ENV: " 600 "}
        self.assertEqual(pr.grace_from_env(env).seconds, 4200)
        # Exactly Backend's 15 minutes is allowed.
        self.assertEqual(pr.grace_from_env({pr.PRESIGN_TTL_ENV: "600", pr.GRACE_MARGIN_ENV: "300"}).seconds, 900)

    def test_invalid_settings_are_refused(self):
        cases = {
            "margin 0": {pr.GRACE_MARGIN_ENV: "0"},
            "ttl 0": {pr.PRESIGN_TTL_ENV: "0"},
            "negative ttl": {pr.PRESIGN_TTL_ENV: "-1"},
            "negative margin": {pr.GRACE_MARGIN_ENV: "-300"},
            "not a number": {pr.PRESIGN_TTL_ENV: "15m"},
            "a fraction": {pr.GRACE_MARGIN_ENV: "300.5"},
            "not ascii digits": {pr.GRACE_MARGIN_ENV: "\u0663\u0660\u0660"},
            "under Backend's 15 minutes": {pr.PRESIGN_TTL_ENV: "600", pr.GRACE_MARGIN_ENV: "299"},
            "over 7 days": {pr.PRESIGN_TTL_ENV: "604800", pr.GRACE_MARGIN_ENV: "1"},
            "absurdly long": {pr.PRESIGN_TTL_ENV: "9" * 40},
        }
        for name, env in cases.items():
            with self.subTest(name), self.assertRaises(pr.ConfigError):
                pr.grace_from_env(env)


if __name__ == "__main__":
    unittest.main()
