"""Unit tests of the package retention plan (no containers, no network, standard library only).

    python3 -m unittest discover -s devops/package-retention -p 'test_*.py'

The throwaway-stack test (real SeaweedFS, real Backend schema) is test-stack.sh.
"""

import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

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


def objects(skill: str, versions, platforms=("claude_code", "codex")) -> list[str]:
    return [key(skill, v, p) for v in versions for p in platforms]


def ok(n: int, in_use=()) -> dict[int, tuple]:
    return {v: (True, v in in_use) for v in range(1, n + 1)}


def takedown(skill: str) -> dict[str, pr.Takedown]:
    return {skill: pr.Takedown(EVENT, skill, f"ledger/2026/12/{EVENT}.json")}


class Retention(unittest.TestCase):
    def test_five_versions_delete_nothing(self):
        p = pr.plan(objects(A, range(1, 6)), {}, {A: record(A, ok(5))})
        self.assertEqual(p.deletes, {})
        self.assertEqual(p.held, [])

    def test_version_6_removes_version_1_on_every_platform(self):
        p = pr.plan(objects(A, range(1, 7)), {}, {A: record(A, ok(6))})
        self.assertEqual(p.deletes, {key(A, 1): "retention", key(A, 1, "codex"): "retention"})

    def test_versions_are_numbers_not_text(self):
        p = pr.plan(objects(A, range(1, 11)), {}, {A: record(A, ok(10))})
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.deletes}), [1, 2, 3, 4, 5])

    def test_a_version_in_use_is_kept(self):
        p = pr.plan(objects(A, range(1, 8)), {}, {A: record(A, ok(7, in_use={1}))})
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.deletes}), [2])

    def test_an_unsuccessful_version_is_neither_counted_nor_deleted(self):
        versions = ok(7)
        versions[7] = (False, False)
        p = pr.plan(objects(A, range(1, 8)), {}, {A: record(A, versions)})
        # successful: 1..6, the 5 highest are 2..6 -> 1 goes; 7 (failed) stays.
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.deletes}), [1])

    def test_skills_are_independent(self):
        p = pr.plan(objects(A, range(1, 7)) + objects(B, range(1, 6)), {}, {A: record(A, ok(6)), B: record(B, ok(5))})
        self.assertTrue(all(k.startswith(A) for k in p.deletes))

    def test_incomplete_metadata_holds_that_skill_only(self):
        versions = ok(7)
        versions[3] = (None, False)
        p = pr.plan(
            objects(A, range(1, 8)) + objects(B, range(1, 7)), {}, {A: record(A, versions), B: record(B, ok(6))}
        )
        self.assertEqual([h["reason"] for h in p.held], ["retention_metadata_incomplete"])
        self.assertTrue(p.deletes and all(k.startswith(B) for k in p.deletes))

    def test_in_use_unknown_holds(self):
        versions = ok(7)
        versions[1] = (True, None)
        p = pr.plan(objects(A, range(1, 8)), {}, {A: record(A, versions)})
        self.assertEqual(p.deletes, {})
        self.assertEqual(p.held[0]["versions"], [1])

    def test_a_storage_key_that_is_not_the_final_key_holds(self):
        rec = record(A, ok(6))
        rec.packages[0] = pr.PackageRow(1, "claude_code", "some/other/key/package.zip", "active")
        p = pr.plan(objects(A, range(1, 7)), {}, {A: rec})
        self.assertEqual(p.deletes, {})
        self.assertEqual(p.held[0]["reason"], "package_row_not_understood")

    def test_another_platform_keeps_its_version_whole(self):
        rec = record(A, ok(7))
        rec.packages.append(pr.PackageRow(1, "chatgpt", key(A, 1, "chatgpt"), "active"))
        p = pr.plan(objects(A, range(1, 8)) + [key(A, 1, "chatgpt")], {}, {A: rec})
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.deletes}), [2])
        self.assertNotIn(key(A, 1, "chatgpt"), p.deletes)

    def test_an_object_on_another_platform_without_a_row_keeps_its_version(self):
        p = pr.plan(objects(A, range(1, 7)) + [key(A, 1, "generic")], {}, {A: record(A, ok(6))})
        self.assertEqual(p.deletes, {})

    def test_a_version_backend_started_to_delete_is_kept(self):
        rec = record(A, ok(6))
        rec.packages = [
            pr.PackageRow(p.version, p.platform, p.storage_key, "pending_deletion" if p.version == 1 else "active")
            for p in rec.packages
        ]
        p = pr.plan(objects(A, range(1, 7)), {}, {A: rec})
        self.assertEqual(p.deletes, {})

    def test_objects_without_database_rows_are_kept(self):
        p = pr.plan(objects(A, range(1, 9)), {}, {A: record(A, ok(6))})
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.deletes}), [1])
        self.assertEqual(p.notes[0]["reason"], "versions_without_database_row")
        self.assertEqual(p.notes[0]["versions"], [7, 8])

    def test_a_skill_unknown_to_the_database_is_kept(self):
        p = pr.plan(objects(A, range(1, 9)), {}, {})
        self.assertEqual(p.deletes, {})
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
        self.assertFalse(set(odd) & set(p.deletes))


class Takedowns(unittest.TestCase):
    def test_a_takedown_removes_every_version_and_platform_even_in_use(self):
        rec = record(A, ok(3, in_use={3}), taken_down=True)
        p = pr.plan(objects(A, range(1, 4)), takedown(A), {A: rec})
        self.assertEqual(p.deletes, {k: "takedown" for k in objects(A, range(1, 4))})
        self.assertEqual(p.held, [])

    def test_a_takedown_does_not_need_complete_metadata(self):
        rec = record(A, {1: (None, None), 2: (True, None)}, taken_down=True)
        p = pr.plan(objects(A, [1, 2]), takedown(A), {A: rec})
        self.assertEqual(len(p.deletes), 4)

    def test_a_ledger_takedown_the_database_lost_still_deletes_and_is_held(self):
        p = pr.plan(objects(A, range(1, 4)), takedown(A), {A: record(A, ok(3))})
        self.assertEqual(len(p.deletes), 6)
        self.assertEqual([h["reason"] for h in p.held], ["takedown_not_in_database"])

    def test_a_database_takedown_without_a_ledger_event_is_held_not_acted_on(self):
        p = pr.plan(objects(A, range(1, 7)), {}, {A: record(A, ok(6), taken_down=True)})
        self.assertEqual([h["reason"] for h in p.held], ["takedown_without_ledger_event"])
        self.assertEqual(set(p.deletes.values()), {"retention"})  # retention only: version 1

    def test_keys_a_takedown_cannot_delete_are_held(self):
        rec = record(A, ok(2), taken_down=True)
        p = pr.plan(objects(A, [1, 2]) + [key(A, 2, "chatgpt")], takedown(A), {A: rec})
        self.assertNotIn(key(A, 2, "chatgpt"), p.deletes)
        self.assertEqual(p.held[0]["reason"], "takedown_left_other_keys")


class Recheck(unittest.TestCase):
    def test_only_keys_both_plans_agree_on(self):
        first = pr.Plan(deletes={"a": "retention", "b": "retention", "c": "takedown"})
        second = pr.Plan(deletes={"a": "retention", "c": "retention"})
        keep, dropped = pr.recheck(first, second)
        self.assertEqual(keep, {"a": "retention"})
        self.assertEqual(dropped, ["b", "c"])

    def test_a_version_put_in_use_between_the_reads_is_not_deleted(self):
        objs = objects(A, range(1, 7))
        first = pr.plan(objs, {}, {A: record(A, ok(6))})
        second = pr.plan(objs, {}, {A: record(A, ok(6, in_use={1}))})
        self.assertEqual(pr.recheck(first, second)[0], {})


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


if __name__ == "__main__":
    unittest.main()
