"""Unit tests of the package retention plan (no containers, no network, standard library only).

    python3 -m unittest discover -s devops/package-retention -p 'test_*.py'

The throwaway-stack test (real SeaweedFS, real Backend schema) is test-stack.sh.
"""

import contextlib
import dataclasses
import json
import sys
import types
import unittest
import unittest.mock
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import package_retention as pr  # noqa: E402

A = "3f2b9c1e-8a4d-4e6f-9b2a-7c5d1e0f4a6b"
B = "0b5e6a52-1d4f-4c1b-8f3e-2a9d7c6b5e41"
EVENT = "9d8c7b6a-5f4e-4d3c-8b2a-1f0e9d8c7b6a"
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


def key(skill: str, version: int, platform: str = "claude_code") -> str:
    return f"{skill}/{version}/{platform}/package.zip"


def record(
    skill: str,
    versions: dict[int, tuple],
    platforms=("claude_code", "codex"),
    taken_down=False,
    status="active",
    hold=False,
    takedown_due=None,
) -> pr.SkillRecord:
    """A skill as read from Backend's tables. A takedown is past its 30 days unless takedown_due=False."""
    rec = pr.SkillRecord(
        taken_down=taken_down,
        takedown_due=taken_down if takedown_due is None else takedown_due,
        retention_hold=hold,
    )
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


def takedown(skill: str, days_ago: int = 45) -> dict[str, pr.Takedown]:
    """A ledger takedown event, by default older than the 30 days."""
    when = NOW - timedelta(days=days_ago)
    return {skill: pr.Takedown(EVENT, skill, f"ledger/{when:%Y/%m}/{EVENT}.json", when)}


def plan(objs, takedowns, db) -> pr.Plan:
    return pr.plan(objs, takedowns, db, now=NOW)


class Retention(unittest.TestCase):
    def test_five_versions_delete_nothing(self):
        p = plan(objects(A, range(1, 6)), {}, {A: record(A, ok(5))})
        self.assertEqual(p.rule, {})
        self.assertEqual(p.held, [])

    def test_version_6_removes_version_1_on_every_platform(self):
        p = plan(objects(A, range(1, 7)), {}, {A: record(A, ok(6))})
        self.assertEqual(p.rule, {key(A, 1): "retention", key(A, 1, "codex"): "retention"})

    def test_versions_are_numbers_not_text(self):
        p = plan(objects(A, range(1, 11)), {}, {A: record(A, ok(10))})
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.rule}), [1, 2, 3, 4, 5])

    def test_a_version_in_use_is_kept(self):
        p = plan(objects(A, range(1, 8)), {}, {A: record(A, ok(7, in_use={1}))})
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.rule}), [2])

    def test_an_unsuccessful_version_is_neither_counted_nor_deleted(self):
        versions = ok(7)
        versions[7] = (False, False)
        p = plan(objects(A, range(1, 8)), {}, {A: record(A, versions)})
        # successful: 1..6, the 5 highest are 2..6 -> 1 goes; 7 (failed) stays.
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.rule}), [1])

    def test_skills_are_independent(self):
        p = plan(objects(A, range(1, 7)) + objects(B, range(1, 6)), {}, {A: record(A, ok(6)), B: record(B, ok(5))})
        self.assertTrue(all(k.startswith(A) for k in p.rule))

    def test_incomplete_metadata_holds_that_version_only(self):
        # As Backend's verified_candidates (#156): v3's success unknown -> v3 held and not counted; successful
        # 1,2,4,5,6,7, the 5 highest are 2,4,5,6,7 -> v1 goes, as Backend marks it. The other skill is untouched.
        versions = ok(7)
        versions[3] = (None, False)
        p = plan(
            objects(A, range(1, 8)) + objects(B, range(1, 7)), {}, {A: record(A, versions), B: record(B, ok(6))}
        )
        self.assertEqual([(h["skill_id"], h["reason"], h["versions"]) for h in p.held],
                         [(A, "retention_metadata_incomplete", [3])])
        self.assertEqual(sorted({k.split("/")[0] + " v" + k.split("/")[1] for k in p.rule}), [f"{B} v1", f"{A} v1"])

    def test_in_use_unknown_holds_that_version_only(self):
        # v1's use unknown: held. It is known successful, so it still counts among the 5 highest only if it is one.
        versions = ok(7)
        versions[1] = (True, None)
        p = plan(objects(A, range(1, 8)), {}, {A: record(A, versions)})
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.rule}), [2])
        self.assertEqual(p.held[0]["versions"], [1])

    def test_a_held_version_never_goes_even_if_old(self):
        # The NULL version is the oldest: it would be removed with full metadata, but is kept until Backend fills it.
        versions = ok(8)
        versions[1] = (True, None)
        versions[2] = (None, None)
        p = plan(objects(A, range(1, 9)), {}, {A: record(A, versions)})
        # successful known: 1,3..8 -> the 5 highest 4..8; 3 goes; 1 and 2 held.
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.rule}), [3])
        self.assertEqual(p.held[0]["versions"], [1, 2])

    def test_a_successful_version_with_unknown_use_still_counts_among_the_five(self):
        # Matches Backend: v7 (successful, in_use NULL) is among the 5 highest, so 1 and 2 go, not only 1.
        versions = ok(7)
        versions[7] = (True, None)
        p = plan(objects(A, range(1, 8)), {}, {A: record(A, versions)})
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.rule}), [1, 2])

    def test_a_storage_key_that_is_not_the_final_key_holds(self):
        rec = record(A, ok(6))
        rec.packages[0] = pr.PackageRow(1, "claude_code", "some/other/key/package.zip", "active")
        p = plan(objects(A, range(1, 7)), {}, {A: rec})
        self.assertEqual(p.rule, {})
        self.assertEqual(p.held[0]["reason"], "package_row_not_understood")

    def test_another_platform_keeps_its_version_whole(self):
        rec = record(A, ok(7))
        rec.packages.append(pr.PackageRow(1, "chatgpt", key(A, 1, "chatgpt"), "active"))
        p = plan(objects(A, range(1, 8)) + [key(A, 1, "chatgpt")], {}, {A: rec})
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.rule}), [2])
        self.assertNotIn(key(A, 1, "chatgpt"), p.rule)

    def test_an_object_on_another_platform_without_a_row_keeps_its_version(self):
        p = plan(objects(A, range(1, 7)) + [key(A, 1, "generic")], {}, {A: record(A, ok(6))})
        self.assertEqual(p.rule, {})

    def test_the_rule_ignores_deletion_status(self):
        # It checks Backend's marks, so a version Backend marked must still be one the rule removes.
        rec = mark(record(A, ok(6)), {1})
        p = plan(objects(A, range(1, 7)), {}, {A: rec})
        self.assertEqual(p.rule, {key(A, 1): "retention", key(A, 1, "codex"): "retention"})

    def test_objects_without_database_rows_are_kept(self):
        p = plan(objects(A, range(1, 9)), {}, {A: record(A, ok(6))})
        self.assertEqual(sorted({int(k.split("/")[1]) for k in p.rule}), [1])
        self.assertEqual(p.notes[0]["reason"], "versions_without_database_row")
        self.assertEqual(p.notes[0]["versions"], [7, 8])

    def test_a_skill_unknown_to_the_database_is_kept(self):
        p = plan(objects(A, range(1, 9)), {}, {})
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
        p = plan(
            odd + objects(A, range(1, 8)), takedown(B), {A: record(A, ok(7)), B: record(B, {}, taken_down=True)}
        )
        self.assertFalse(set(odd) & set(p.rule))


class Takedowns(unittest.TestCase):
    def test_a_takedown_removes_every_version_and_platform_even_in_use(self):
        rec = record(A, ok(3, in_use={3}), taken_down=True)
        p = plan(objects(A, range(1, 4)), takedown(A), {A: rec})
        self.assertEqual(p.rule, {k: "takedown" for k in objects(A, range(1, 4))})
        self.assertEqual(p.held, [])

    def test_a_takedown_holds_only_the_versions_with_incomplete_metadata(self):
        # As Backend's takedown marking (#156): v2 and v3 are held, v1 goes (in use or not).
        rec = record(A, {1: (True, True), 2: (None, None), 3: (True, None)}, taken_down=True)
        p = plan(objects(A, [1, 2, 3]), takedown(A), {A: rec})
        self.assertEqual(p.rule, {key(A, 1): "takedown", key(A, 1, "codex"): "takedown"})
        self.assertEqual([(h["reason"], h["versions"]) for h in p.held], [("retention_metadata_incomplete", [2, 3])])

    def test_a_marked_takedown_version_with_incomplete_metadata_is_not_deleted(self):
        rec = mark(record(A, {1: (True, False), 2: (True, None)}, taken_down=True), {1, 2})
        p = plan(objects(A, [1, 2]), takedown(A), {A: rec})
        self.assertEqual(p.deletes, {key(A, 1): "takedown", key(A, 1, "codex"): "takedown"})
        self.assertEqual(sorted(h["reason"] for h in p.held), ["marked_but_rule_keeps", "retention_metadata_incomplete"])

    def test_a_ledger_takedown_the_database_lost_still_deletes_and_is_held(self):
        p = plan(objects(A, range(1, 4)), takedown(A), {A: record(A, ok(3))})
        self.assertEqual(len(p.rule), 6)
        self.assertEqual([h["reason"] for h in p.held], ["takedown_not_in_database"])

    def test_a_database_takedown_without_a_ledger_event_is_held_not_acted_on(self):
        p = plan(objects(A, range(1, 7)), {}, {A: record(A, ok(6), taken_down=True)})
        self.assertEqual([h["reason"] for h in p.held], ["takedown_without_ledger_event"])
        self.assertEqual(set(p.rule.values()), {"retention"})  # retention only: version 1

    def test_keys_a_takedown_cannot_delete_are_held(self):
        rec = record(A, ok(2), taken_down=True)
        p = plan(objects(A, [1, 2]) + [key(A, 2, "chatgpt")], takedown(A), {A: rec})
        self.assertNotIn(key(A, 2, "chatgpt"), p.rule)
        self.assertEqual(p.held[0]["reason"], "takedown_left_other_keys")


class BackendMarks(unittest.TestCase):
    def test_nothing_is_deleted_until_backend_marks_it(self):
        p = plan(objects(A, range(1, 7)), {}, {A: record(A, ok(6))})
        self.assertEqual(p.deletes, {})
        self.assertEqual(p.waiting, {key(A, 1): "retention", key(A, 1, "codex"): "retention"})

    def test_marked_within_the_grace_period_waits(self):
        p = plan(objects(A, range(1, 7)), {}, {A: mark(record(A, ok(6)), {1}, due=False)})
        self.assertEqual(p.deletes, {})
        self.assertEqual(len(p.waiting), 2)

    def test_marked_and_due_is_deleted_with_its_row_id(self):
        p = plan(objects(A, range(1, 7)), {}, {A: mark(record(A, ok(6)), {1})})
        self.assertEqual(p.deletes, {key(A, 1): "retention", key(A, 1, "codex"): "retention"})
        self.assertEqual(p.ids[key(A, 1)], f"id-{key(A, 1)}")
        self.assertEqual((p.waiting, p.held), ({}, []))

    def test_a_marked_version_the_rule_keeps_is_held_not_deleted(self):
        # Backend marked version 3, which is among the 5 highest: the rule keeps it.
        p = plan(objects(A, range(1, 7)), {}, {A: mark(record(A, ok(6)), {3})})
        self.assertNotIn(key(A, 3), p.deletes)
        self.assertEqual([h["reason"] for h in p.held], ["marked_but_rule_keeps"])
        self.assertEqual(p.held[0]["keys"], [key(A, 3), key(A, 3, "codex")])

    def test_a_marked_version_now_in_use_is_held(self):
        p = plan(objects(A, range(1, 7)), {}, {A: mark(record(A, ok(6, in_use={1})), {1})})
        self.assertEqual(p.deletes, {})
        self.assertEqual(p.held[0]["reason"], "marked_but_rule_keeps")

    def test_a_skill_with_one_null_version_still_deletes_its_other_marked_versions(self):
        # Backend marks v1 (v4's success unknown); the job deletes it and holds v4 only.
        versions = ok(7)
        versions[4] = (None, False)
        p = plan(objects(A, range(1, 8)), {}, {A: mark(record(A, versions), {1})})
        self.assertEqual(p.deletes, {key(A, 1): "retention", key(A, 1, "codex"): "retention"})
        self.assertEqual([(h["reason"], h["versions"]) for h in p.held], [("retention_metadata_incomplete", [4])])

    def test_a_marked_null_version_is_held_not_deleted(self):
        versions = ok(7)
        versions[1] = (True, None)
        p = plan(objects(A, range(1, 8)), {}, {A: mark(record(A, versions), {1})})
        self.assertEqual(p.deletes, {})
        self.assertEqual(sorted(h["reason"] for h in p.held), ["marked_but_rule_keeps", "retention_metadata_incomplete"])

    def test_a_marked_row_whose_object_is_gone_is_reported_absent(self):
        # An earlier run deleted the object, then could not report it.
        objs = [k for k in objects(A, range(1, 7)) if k != key(A, 1)]
        p = plan(objs, {}, {A: mark(record(A, ok(6)), {1})})
        self.assertEqual(p.deletes, {key(A, 1, "codex"): "retention"})
        self.assertEqual(p.absent, [key(A, 1)])
        self.assertEqual(p.ids[key(A, 1)], f"id-{key(A, 1)}")

    def test_a_skill_with_no_objects_left_still_reports_absent_rows(self):
        p = plan([], {}, {A: mark(record(A, ok(6)), {1})})
        self.assertEqual(p.absent, [key(A, 1), key(A, 1, "codex")])

    def test_a_row_with_a_wrong_storage_key_is_never_reported(self):
        rec = mark(record(A, ok(6)), {1})
        rec.packages[0] = pr.PackageRow(1, "claude_code", "x/1/claude_code/package.zip", "pending_deletion", "i", True)
        p = plan(objects(A, range(2, 7)), {}, {A: rec})
        self.assertNotIn("x/1/claude_code/package.zip", p.absent)
        self.assertEqual(p.held[0]["reason"], "package_row_not_understood")

    def test_a_marked_takedown_is_deleted_every_version(self):
        rec = mark(record(A, ok(3, in_use={3}), taken_down=True), {1, 2, 3})
        p = plan(objects(A, range(1, 4)), takedown(A), {A: rec})
        self.assertEqual(p.deletes, {k: "takedown" for k in objects(A, range(1, 4))})

    def test_an_unmarked_takedown_waits(self):
        p = plan(objects(A, range(1, 4)), takedown(A), {A: record(A, ok(3), taken_down=True)})
        self.assertEqual(p.deletes, {})
        self.assertEqual(set(p.waiting.values()), {"takedown"})

    def test_the_object_of_a_deleted_row_is_kept_and_noted(self):
        p = plan(objects(A, range(1, 7)), {}, {A: mark(record(A, ok(6)), {1}, status="deleted")})
        self.assertNotIn(key(A, 1), p.deletes)
        self.assertEqual(p.notes[0]["reason"], "object_of_deleted_row")


class Holds(unittest.TestCase):
    def test_a_held_skill_loses_nothing_even_rows_marked_before_the_hold(self):
        rec = mark(record(A, ok(7), hold=True), {1, 2})
        objs = [k for k in objects(A, range(1, 8)) if k != key(A, 2)]  # A v2 claude_code already gone
        p = plan(objs, {}, {A: rec})
        self.assertEqual((p.rule, p.deletes, p.absent, p.waiting, p.held), ({}, {}, [], {}, []))
        self.assertEqual(p.protected, {A: "retention_hold"})
        note = next(n for n in p.notes if n["reason"] == "retention_hold")
        self.assertEqual(note["skipped_marked"], sorted([key(A, 1), key(A, 1, "codex"), key(A, 2), key(A, 2, "codex")]))

    def test_a_held_skill_with_no_object_left_reports_nothing(self):
        # Every object gone (an earlier run deleted them, then could not report): rows only, and a hold.
        p = plan([], {}, {A: mark(record(A, ok(6), hold=True), {1})})
        self.assertEqual((p.absent, p.deletes), ([], {}))
        self.assertEqual(p.protected, {A: "retention_hold"})
        # The same without the hold is reported absent, as before.
        self.assertEqual(plan([], {}, {A: mark(record(A, ok(6)), {1})}).absent, [key(A, 1), key(A, 1, "codex")])

    def test_a_takedown_in_its_30_days_with_no_object_left_reports_nothing(self):
        rec = mark(record(A, ok(6), taken_down=True, takedown_due=False), {1})
        self.assertEqual(plan([], {}, {A: rec}).absent, [])

    def test_a_hold_wins_over_a_takedown_past_its_30_days(self):
        rec = mark(record(A, ok(3), taken_down=True, hold=True), {1, 2, 3})
        p = plan(objects(A, range(1, 4)), takedown(A), {A: rec})
        self.assertEqual((p.rule, p.deletes, p.held), ({}, {}, []))
        self.assertEqual(p.protected, {A: "retention_hold"})

    def test_a_hold_on_one_skill_does_not_stop_another(self):
        db = {A: mark(record(A, ok(6), hold=True), {1}), B: mark(record(B, ok(6)), {1})}
        p = plan(objects(A, range(1, 7)) + objects(B, range(1, 7)), {}, db)
        self.assertEqual(p.deletes, {key(B, 1): "retention", key(B, 1, "codex"): "retention"})

    def test_a_ledger_takedown_the_database_lost_is_still_held_for_a_human_under_a_hold(self):
        p = plan(objects(A, range(1, 4)), takedown(A), {A: record(A, ok(3), hold=True)})
        self.assertEqual([h["reason"] for h in p.held], ["takedown_not_in_database"])
        self.assertEqual(p.rule, {})


class TakedownPeriod(unittest.TestCase):
    def test_within_30_days_by_the_database_nothing_goes(self):
        rec = mark(record(A, ok(3), taken_down=True, takedown_due=False), {1, 2, 3})
        p = plan(objects(A, range(1, 4)), takedown(A), {A: rec})
        self.assertEqual((p.rule, p.deletes, p.waiting, p.held), ({}, {}, {}, []))
        self.assertEqual(p.protected, {A: "takedown_retention_period"})

    def test_within_30_days_by_the_ledger_nothing_goes(self):
        # The later of the two times counts: the database says 30 days, the ledger's event is 29 days old.
        rec = mark(record(A, ok(3), taken_down=True), {1, 2, 3})
        p = plan(objects(A, range(1, 4)), takedown(A, days_ago=29), {A: rec})
        self.assertEqual(p.deletes, {})
        self.assertEqual(p.protected, {A: "takedown_retention_period"})

    def test_exactly_30_days_by_the_ledger_goes(self):
        rec = mark(record(A, ok(3), taken_down=True), {1, 2, 3})
        p = plan(objects(A, range(1, 4)), takedown(A, days_ago=30), {A: rec})
        self.assertEqual(p.deletes, {k: "takedown" for k in objects(A, range(1, 4))})

    def test_a_retention_mark_made_before_the_takedown_waits_out_the_30_days(self):
        # Backend marked version 1 for retention; then the skill was taken down. Not deleted, and not held: a note.
        rec = mark(record(A, ok(6), taken_down=True, takedown_due=False), {1})
        p = plan(objects(A, range(1, 7)), takedown(A, days_ago=1), {A: rec})
        self.assertEqual((p.deletes, p.held), ({}, []))
        note = next(n for n in p.notes if n["reason"] == "takedown_retention_period")
        self.assertEqual(note["skipped_marked"], [key(A, 1), key(A, 1, "codex")])

    def test_a_ledger_only_takedown_counts_its_30_days_from_the_ledger(self):
        p = plan(objects(A, range(1, 4)), takedown(A, days_ago=2), {A: record(A, ok(3))})
        self.assertEqual(p.rule, {})
        self.assertEqual([h["reason"] for h in p.held], ["takedown_not_in_database"])
        self.assertEqual(p.protected, {A: "takedown_retention_period"})

    def test_a_database_takedown_without_a_ledger_event_in_its_30_days_keeps_everything(self):
        rec = mark(record(A, ok(6), taken_down=True, takedown_due=False), {1})
        p = plan(objects(A, range(1, 7)), {}, {A: rec})
        self.assertEqual((p.rule, p.deletes), ({}, {}))
        self.assertEqual([h["reason"] for h in p.held], ["takedown_without_ledger_event"])
        self.assertEqual(p.protected, {A: "takedown_retention_period"})

    def test_the_latest_ledger_event_sets_the_time(self):
        def body(event_id, created):
            return json.dumps(
                {
                    "schema_version": 1,
                    "event_id": event_id,
                    "action": "takedown",
                    "skill_id": A,
                    "created_at": created,
                }
            ).encode()

        old, new = str(uuid.UUID(int=1)), str(uuid.UUID(int=2))
        files = {
            f"ledger/2026/10/{old}.json": body(old, "2026-10-01T00:00:00Z"),
            f"ledger/2026/12/{new}.json": body(new, "2026-12-10T00:00:00Z"),
        }
        s3 = types.SimpleNamespace(
            get_object=lambda Bucket, Key: {"Body": types.SimpleNamespace(read=lambda n: files[Key])}  # noqa: N803
        )
        with unittest.mock.patch.object(pr, "list_keys", lambda _s3, _bucket: list(files)):
            event = pr.read_takedowns(s3)[A]
        self.assertEqual(event.key, f"ledger/2026/10/{old}.json")  # the first is reported
        self.assertEqual(event.created_at, datetime(2026, 12, 10, tzinfo=UTC))  # the last one counts


class Load(unittest.TestCase):
    def test_columns_map_to_the_record_and_one_skill_is_filtered(self):
        seen = []

        class Cur:
            def execute(self, sql, args):
                seen.append((sql, args))
                if "FROM skills" in sql:
                    return [(A, True, False, True)]
                if "FROM skill_versions" in sql and "JOIN" not in sql:
                    return [(A, 1, True, None)]
                return [(A, 1, "codex", key(A, 1, "codex"), "pending_deletion", "p1", True)]

        db = pr.load(Cur(), 1200, A)
        rec = db[A]
        self.assertEqual((rec.taken_down, rec.takedown_due, rec.retention_hold), (True, False, True))
        self.assertEqual(rec.versions, {1: pr.Version(True, None)})
        self.assertEqual(rec.packages[0].package_id, "p1")
        self.assertTrue(all("%(skill)s" in sql for sql, _ in seen))
        self.assertEqual(seen[0][1], {"grace": 1200, "takedown_days": 30, "skill": A})

    def test_a_null_hold_counts_as_a_hold(self):
        self.assertIn("coalesce(retention_hold, true)", pr.SQL_SKILLS)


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


class FakeDatabase:
    """As LockedDatabase over Backend's tables (`db`, shared between runs): locked() is Backend's lock (on_lock runs
    first, as a transaction that committed before the lock was granted), load_skill re-reads, report is the function
    (it moves the row as Backend's does)."""

    class Retryable(Exception):
        pass

    def __init__(self, db, refuse=(), broken=0, broken_load=0, on_lock=None):
        self.db, self.refuse, self.broken, self.broken_load, self.on_lock = db, set(refuse), broken, broken_load, on_lock
        self.retryable = (FakeDatabase.Retryable,)
        self.calls, self.locks, self.in_lock, self.closed = [], 0, False, 0

    @contextlib.contextmanager
    def locked(self):
        self.locks += 1
        if self.on_lock:
            self.on_lock(self.db)
        self.in_lock = True
        try:
            yield self
        finally:
            self.in_lock = False

    def load_skill(self, skill):
        assert self.in_lock, "re-read outside the lock"
        if self.broken_load:
            self.broken_load -= 1
            raise self.Retryable("server closed the connection")
        return {skill: self.db[skill]} if skill in self.db else {}

    def report(self, package_id, attempt_id, result):
        assert self.in_lock, "reported outside the lock"
        self.calls.append((package_id, attempt_id, result))
        if self.broken:
            self.broken -= 1
            raise self.Retryable("server closed the connection")
        if package_id in self.refuse:
            raise RuntimeError("Package is not pending deletion\nCONTEXT: ...")
        status = "deleted" if result == "deleted" else "pending_deletion"
        for rec in self.db.values():
            rec.packages = [
                dataclasses.replace(p, status=status, due=status == "pending_deletion")
                if p.package_id == package_id
                else p
                for p in rec.packages
            ]
        return status

    def close(self):
        self.closed += 1


class Locked(unittest.TestCase):
    """The deletion pass: each key re-checked, deleted and reported under Backend's lock."""

    def setUp(self):
        self.lines = []
        patchers = [
            unittest.mock.patch.object(pr, "log", lambda what, **f: self.lines.append({"what": what, **f})),
            unittest.mock.patch.object(pr.time, "sleep"),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)

    def go(self, db, objs, database=None, s3=None, takedowns=None):
        first = pr.plan(objs, takedowns or {}, db)
        s3 = s3 or FakeS3(objs)
        database = database or FakeDatabase(db)
        out = pr.delete_and_report(s3, database, first, first.deletes, first.absent, objs, takedowns or {})
        return out, s3, database

    def whats(self, what):
        return [line for line in self.lines if line["what"] == what]

    def test_each_key_takes_the_lock_and_is_reported_under_it(self):
        out, s3, database = self.go({A: mark(record(A, ok(6)), {1})}, objects(A, range(1, 7)))
        self.assertEqual(sorted(s3.deleted), [key(A, 1), key(A, 1, "codex")])
        self.assertEqual((database.locks, out["deleted"], out["reported"], out["problems"]), (2, 2, 2, []))
        self.assertEqual([c[2] for c in database.calls], ["deleted", "deleted"])
        self.assertEqual(len({c[1] for c in database.calls}), 2)
        for call in database.calls:
            self.assertEqual(str(uuid.UUID(call[1])), call[1])

    def test_a_hold_set_after_the_plan_skips_every_key_and_reports_nothing(self):
        db = {A: mark(record(A, ok(6)), {1})}
        first = pr.plan(objects(A, range(1, 7)), {}, db)

        def set_hold(tables):
            tables[A].retention_hold = True

        database, s3 = FakeDatabase(db, on_lock=set_hold), FakeS3(objects(A, range(1, 7)))
        out = pr.delete_and_report(s3, database, first, first.deletes, first.absent, objects(A, range(1, 7)), {})
        self.assertEqual((s3.deleted, database.calls, out["skipped_on_recheck"]), ([], [], 2))
        self.assertEqual({line["why"] for line in self.whats("skipped_on_recheck")}, {"retention_hold"})

    def test_a_hold_also_skips_the_report_of_an_object_already_gone(self):
        db = {A: mark(record(A, ok(6)), {1})}
        objs = [k for k in objects(A, range(1, 7)) if k != key(A, 1)]
        first = pr.plan(objs, {}, db)
        self.assertEqual(first.absent, [key(A, 1)])
        database = FakeDatabase(db, on_lock=lambda tables: setattr(tables[A], "retention_hold", True))
        out = pr.delete_and_report(FakeS3(objs), database, first, first.deletes, first.absent, objs, {})
        self.assertEqual((database.calls, out["reported"], out["skipped_on_recheck"]), ([], 0, 2))

    def test_two_runs_racing_on_the_lock_one_deletes_one_skips(self):
        db = {A: mark(record(A, ok(6)), {1})}
        objs = objects(A, range(1, 7))
        s3 = FakeS3(objs)
        # Both planned before either took the lock.
        first, second = pr.plan(objs, {}, db), pr.plan(objs, {}, db)
        database = FakeDatabase(db)
        one = pr.delete_and_report(s3, database, first, first.deletes, first.absent, objs, {})
        two = pr.delete_and_report(s3, database, second, second.deletes, second.absent, objs, {})
        self.assertEqual((one["deleted"], one["reported"], one["skipped_on_recheck"]), (2, 2, 0))
        self.assertEqual((two["deleted"], two["reported"], two["skipped_on_recheck"], two["problems"]), (0, 0, 2, []))
        self.assertEqual(len(database.calls), 2)  # one attempt per row
        self.assertEqual({line["why"] for line in self.whats("skipped_on_recheck")}, {"now_deleted"})

    def test_a_version_put_in_use_after_the_plan_is_skipped(self):
        db = {A: mark(record(A, ok(6)), {1})}
        objs = objects(A, range(1, 7))
        first = pr.plan(objs, {}, db)

        def in_use(tables):
            tables[A].versions[1] = pr.Version(True, True)

        database = FakeDatabase(db, on_lock=in_use)
        out = pr.delete_and_report(FakeS3(objs), database, first, first.deletes, first.absent, objs, {})
        self.assertEqual((out["deleted"], out["skipped_on_recheck"]), (0, 2))
        self.assertEqual({line["why"] for line in self.whats("skipped_on_recheck")}, {"rule_keeps"})

    def test_a_takedown_reversed_after_the_plan_is_skipped(self):
        db = {A: mark(record(A, ok(3, in_use={3}), taken_down=True), {1, 2, 3})}
        objs = objects(A, range(1, 4))
        first = pr.plan(objs, takedown(A), db)
        self.assertEqual(len(first.deletes), 6)
        database = FakeDatabase(db, on_lock=lambda tables: setattr(tables[A], "takedown_due", False))
        out = pr.delete_and_report(FakeS3(objs), database, first, first.deletes, first.absent, objs, takedown(A))
        self.assertEqual((out["deleted"], out["skipped_on_recheck"]), (0, 6))

    def test_a_broken_connection_after_the_delete_resends_the_same_attempt_id(self):
        db = {A: mark(record(A, ok(6), platforms=("claude_code",)), {1})}
        objs = [key(A, v) for v in range(1, 7)]
        out, s3, database = self.go(db, objs, database=FakeDatabase(db, broken=1))
        self.assertEqual(s3.deleted, [key(A, 1)])  # deleted once
        self.assertEqual(len(database.calls), 2)
        self.assertEqual(database.calls[0], database.calls[1])  # the same package, attempt_id and result
        self.assertEqual((database.locks, out["reported"], out["problems"]), (2, 1, []))

    def test_a_broken_connection_before_the_delete_starts_the_key_over(self):
        db = {A: mark(record(A, ok(6), platforms=("claude_code",)), {1})}
        objs = [key(A, v) for v in range(1, 7)]
        out, s3, database = self.go(db, objs, database=FakeDatabase(db, broken_load=1))
        self.assertEqual((s3.deleted, out["reported"], database.locks), ([key(A, 1)], 1, 2))

    def test_a_connection_that_stays_broken_is_a_problem_and_the_row_stays_pending(self):
        db = {A: mark(record(A, ok(6), platforms=("claude_code",)), {1})}
        objs = [key(A, v) for v in range(1, 7)]
        out, _s3, database = self.go(db, objs, database=FakeDatabase(db, broken=pr.REPORT_TRIES))
        self.assertEqual((out["deleted"], out["reported"], out["problems"]), (1, 0, [key(A, 1)]))
        self.assertEqual(len({c[1] for c in database.calls}), 1)
        self.assertEqual(len(self.whats("report_failed")), 1)

    def test_a_failed_delete_is_reported_failed(self):
        db = {A: mark(record(A, ok(6)), {1})}
        objs = objects(A, range(1, 7))
        out, s3, database = self.go(db, objs, s3=FakeS3(objs, fail={key(A, 1)}))
        self.assertEqual(sorted((c[0], c[2]) for c in database.calls), [
            (f"id-{key(A, 1)}", "failed"), (f"id-{key(A, 1, 'codex')}", "deleted")
        ])
        self.assertEqual((out["deleted"], out["failed"], out["problems"]), (1, 1, [key(A, 1)]))

    def test_a_refused_report_is_a_problem_and_the_rest_go_on(self):
        db = {A: mark(record(A, ok(6)), {1})}
        objs = objects(A, range(1, 7))
        out, _s3, _db = self.go(db, objs, database=FakeDatabase(db, refuse={f"id-{key(A, 1)}"}))
        self.assertEqual((out["deleted"], out["reported"], out["problems"]), (2, 1, [key(A, 1)]))

    def test_an_absent_key_that_came_back_is_not_reported(self):
        db = {A: mark(record(A, ok(6)), {1})}
        objs = [k for k in objects(A, range(1, 7)) if k != key(A, 1)]
        first = pr.plan(objs, {}, db)
        database = FakeDatabase(db)
        out = pr.delete_and_report(FakeS3(objs + [key(A, 1)]), database, first, {}, first.absent, objs, {})
        self.assertEqual((database.calls, out["problems"]), ([], [key(A, 1)]))


class Mark(unittest.TestCase):
    def setUp(self):
        self.lines = []
        patcher = unittest.mock.patch.object(pr, "log", lambda what, **f: self.lines.append({"what": what, **f}))
        patcher.start()
        self.addCleanup(patcher.stop)

    def mark(self, module=True, exists=True, granted=True, before=(), after=(), worker_exit=0, env=None, switch=True):
        ran = []

        def backend_switch():
            if isinstance(switch, Exception):
                raise switch
            return switch

        def run(argv, check):
            ran.append(argv)
            return types.SimpleNamespace(returncode=worker_exit)

        env = {"DATABASE_URL": "postgresql+psycopg://u@h/d", pr.MARKING_APPLY_ENV: "true", pr.BACKEND_MARKING_ENV: "true"} if env is None else env
        with (
            unittest.mock.patch.object(pr, "backend_marking_switch", backend_switch),
            unittest.mock.patch.object(pr, "mark_module_present", lambda: module),
            unittest.mock.patch.object(pr, "mark_database", lambda url: (exists, granted, set(before))),
            unittest.mock.patch.object(pr, "pending_keys", lambda url: set(after)),
            unittest.mock.patch.object(pr.subprocess, "run", run),
            unittest.mock.patch.dict("os.environ", env, clear=True),
        ):
            code = pr.mark()
        return code, ran

    def test_off_unless_both_switches_are_on_one_line_naming_the_off_one_and_nothing_run_or_read(self):
        ours, backends = pr.MARKING_APPLY_ENV, pr.BACKEND_MARKING_ENV
        for env, off in (
            ({"DATABASE_URL": "postgresql+psycopg://u@h/d"}, ours),
            ({ours: "false", backends: "true"}, ours),
            ({ours: "", backends: "true"}, ours),
            ({ours: "true"}, backends),
            ({ours: "true", backends: "false"}, backends),
            ({ours: "true", backends: ""}, backends),
        ):
            with self.subTest(env):
                self.lines.clear()
                read = []
                with (
                    unittest.mock.patch.object(pr, "backend_marking_switch", lambda: read.append("settings") or True),
                    unittest.mock.patch.object(pr, "mark_module_present", lambda: read.append("module") or True),
                    unittest.mock.patch.object(pr, "mark_database", lambda url: read.append("db") or (True, True, set())),
                    unittest.mock.patch.object(pr.subprocess, "run", lambda *a, **k: read.append("worker")),
                    unittest.mock.patch.dict("os.environ", env, clear=True),
                ):
                    self.assertEqual(pr.mark(), 0)
                self.assertEqual(read, [])
                self.assertEqual([(line["what"], line["switch"]) for line in self.lines], [("marking_disabled", off)])

    def test_marking_apply_must_be_exactly_true_or_false(self):
        for value in ("True", "1", "yes", " true"):
            with self.subTest(value):
                self.lines.clear()
                code, ran = self.mark(env={"DATABASE_URL": "postgresql://u@h/d", pr.MARKING_APPLY_ENV: value})
                self.assertEqual((code, ran), (1, []))
                self.assertEqual([line["what"] for line in self.lines], ["mark_error", "mark_summary"])

    def test_backends_switch_must_be_exactly_true_or_false_here(self):
        # Backend reads " TRUE " as on and "yes" as off; this deployment refuses both, whatever its own switch says.
        for value in ("True", " TRUE ", "1", "yes"):
            for ours in ("true", "false"):
                with self.subTest(value=value, ours=ours):
                    self.lines.clear()
                    env = {pr.MARKING_APPLY_ENV: ours, pr.BACKEND_MARKING_ENV: value}
                    code, ran = self.mark(env=env)
                    self.assertEqual((code, ran), (1, []))
                    self.assertEqual([line["what"] for line in self.lines], ["mark_error", "mark_summary"])
                    self.assertIn("RETENTION_MARKING_ENABLED must be exactly true or false", self.lines[0]["detail"])

    def test_a_backend_without_the_switch_is_skipped(self):
        # Before 57b8fb9 Backend's worker marks unconditionally: both switches can't be on, so it isn't run.
        code, ran = self.mark(switch=None)
        self.assertEqual((code, ran), (0, []))
        self.assertEqual([line["what"] for line in self.lines], ["mark_start", "mark_skipped"])
        self.assertIn("no RETENTION_MARKING_ENABLED", self.lines[-1]["detail"])

    def test_backends_settings_reading_it_off_is_skipped(self):
        code, ran = self.mark(switch=False)
        self.assertEqual((code, ran), (0, []))
        self.assertIn("read RETENTION_MARKING_ENABLED as off", self.lines[-1]["detail"])

    def test_backends_settings_unreadable_marks_nothing_and_exits_1(self):
        code, ran = self.mark(switch=pr.InputError("Backend's settings could not be read (exit 1): boom"))
        self.assertEqual((code, ran), (1, []))
        self.assertEqual([line["what"] for line in self.lines], ["mark_start", "mark_error", "mark_summary"])

    def test_backends_switch_is_read_from_backends_own_settings(self):
        calls = []

        def answer(stdout, code=0):
            def run(argv, **kwargs):
                calls.append(argv)
                return types.SimpleNamespace(returncode=code, stdout=stdout, stderr="trace")

            return run

        for stdout, expected in (("True\n", True), ("False\n", False), ("None\n", None), ("a warning\nTrue\n", True)):
            with self.subTest(stdout), unittest.mock.patch.object(pr.subprocess, "run", answer(stdout)):
                self.assertIs(pr.backend_marking_switch(), expected)
        self.assertEqual(calls[0][:2], [sys.executable, "-c"])
        self.assertIn("from backend.app.core.config import settings", calls[0][2])
        for stdout, code in (("True\n", 1), ("", 0), ("yes\n", 0)):
            with self.subTest(stdout=stdout, code=code), unittest.mock.patch.object(pr.subprocess, "run", answer(stdout, code)):
                with self.assertRaises(pr.InputError):
                    pr.backend_marking_switch()

    def test_without_the_worker_module_it_skips(self):
        code, ran = self.mark(module=False)
        self.assertEqual((code, ran), (0, []))
        self.assertEqual([line["what"] for line in self.lines], ["mark_start", "mark_skipped"])

    def test_without_the_function_it_skips(self):
        code, ran = self.mark(exists=False, granted=False)
        self.assertEqual((code, ran), (0, []))
        self.assertEqual(self.lines[-1]["detail"], "report_package_deletion not installed, skipping")

    def test_without_the_grant_it_marks_nothing_and_exits_1(self):
        code, ran = self.mark(granted=False)
        self.assertEqual((code, ran), (1, []))
        self.assertEqual([line["what"] for line in self.lines], ["mark_start", "mark_refused", "mark_summary"])

    def test_without_a_database_url_it_exits_1(self):
        code, ran = self.mark(env={pr.MARKING_APPLY_ENV: "true", pr.BACKEND_MARKING_ENV: "true"})
        self.assertEqual((code, ran), (1, []))

    def test_it_runs_backends_worker_and_logs_what_it_marked(self):
        code, ran = self.mark(before={"a"}, after={"a", "b", "c"})
        self.assertEqual(code, 0)
        self.assertEqual(ran, [[sys.executable, "-m", "backend.app.services.retention_worker"]])
        self.assertEqual([line["key"] for line in self.lines if line["what"] == "marked"], ["b", "c"])
        self.assertEqual(self.lines[-1]["marked"], 2)

    def test_a_failed_worker_exits_1(self):
        code, _ = self.mark(worker_exit=1)
        self.assertEqual((code, self.lines[-1]["worker_exit_code"]), (1, 1))

    def test_the_sqlalchemy_url_is_given_to_psycopg_without_the_driver(self):
        seen = []
        with (
            unittest.mock.patch.object(pr, "mark_module_present", lambda: True),
            unittest.mock.patch.object(pr, "backend_marking_switch", lambda: True),
            unittest.mock.patch.object(pr, "mark_database", lambda url: seen.append(url) or (False, False, set())),
            unittest.mock.patch.dict(
                "os.environ",
                {"DATABASE_URL": "postgresql+psycopg://u@h:5432/d", pr.MARKING_APPLY_ENV: "true", pr.BACKEND_MARKING_ENV: "true"},
                clear=True,
            ),
        ):
            pr.mark()
        self.assertEqual(seen, ["postgresql://u@h:5432/d"])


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


class Run(unittest.TestCase):
    def run_job(self, apply, db, objs, refuse=(), max_deletes=1000, function="ok", read_database=None):
        s3 = FakeS3(objs)
        reporter = FakeDatabase(db, refuse=refuse)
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
            locked_s3_client=lambda: s3,
            list_keys=lambda _s3, _bucket, prefix="": sorted(s3.keys),
            read_takedowns=lambda _s3: {},
            read_database=read_database or (lambda _grace: db),
            LockedDatabase=lambda _url, _grace: reporter,
            log=lambda what, **f: lines.append({"what": what, **f}),
        ):
            code = pr.run(apply, max_deletes)
        self.s3_opened = bool(s3_opened)
        self.state_checked = bool(state_checked)
        return code, s3, reporter, lines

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
        code, *_ = self.run_job(True, db, objects(A, range(1, 7)), refuse={f"id-{key(A, 1)}"})
        self.assertEqual(code, 1)

    def test_a_skip_on_recheck_is_counted_and_is_not_an_error(self):
        db = {A: mark(record(A, ok(6)), {1})}

        def read_database(_grace):
            # The plan sees no hold; by the time each key takes the lock, the hold is set.
            snapshot = {A: dataclasses.replace(db[A], packages=list(db[A].packages))}
            db[A].retention_hold = True
            return snapshot

        code, s3, rep, lines = self.run_job(True, db, objects(A, range(1, 7)), read_database=read_database)
        self.assertEqual((code, s3.deleted, rep.calls), (0, [], []))
        self.assertEqual((lines[-1]["skipped_on_recheck"], lines[-1]["deleted"], lines[-1]["reported"]), (2, 0, 0))

    def test_the_dry_run_takes_no_lock(self):
        code, _s3, rep, _ = self.run_job(False, {A: mark(record(A, ok(6)), {1})}, objects(A, range(1, 7)))
        self.assertEqual((code, rep.locks), (0, 0))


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

    def test_the_marking_runs_at_least_the_grace_before_the_deletion_pass(self):
        good = [("04:30", "05:00"), ("04:40", "05:00"), ("23:50", "00:30"), ("05:10", "05:00")]
        bad = [("04:50", "05:00"), ("05:00", "05:00"), ("00:20", "00:30")]
        for mark_at, at in good:
            env = {"PACKAGE_RETENTION_MARK_AT": mark_at, "PACKAGE_RETENTION_AT": at}
            with self.subTest(env), unittest.mock.patch.dict("os.environ", env, clear=True):
                self.assertEqual(pr.schedule_settings("mark")[0], tuple(int(x) for x in mark_at.split(":")))
                self.assertEqual(pr.schedule_settings("delete")[0], tuple(int(x) for x in at.split(":")))
        for mark_at, at in bad:
            env = {"PACKAGE_RETENTION_MARK_AT": mark_at, "PACKAGE_RETENTION_AT": at}
            for step in ("mark", "delete"):
                with self.subTest(env, step=step), unittest.mock.patch.dict("os.environ", env, clear=True):
                    with self.assertRaises(SystemExit) as caught:
                        pr.schedule_settings(step)
                    self.assertIn("must be at least the grace", str(caught.exception))

    def test_a_longer_grace_needs_an_earlier_marking(self):
        env = {pr.PRESIGN_TTL_ENV: "3600"}  # grace 3900 s: 04:30 is 30 minutes before 05:00, not enough
        with unittest.mock.patch.dict("os.environ", env, clear=True), self.assertRaises(SystemExit):
            pr.schedule_settings()
        with unittest.mock.patch.dict("os.environ", env | {"PACKAGE_RETENTION_MARK_AT": "03:30"}, clear=True):
            self.assertEqual(pr.schedule_settings()[0], (5, 0))

    def test_a_bad_marking_flag_refuses_both_schedules(self):
        for name in (pr.MARKING_APPLY_ENV, pr.BACKEND_MARKING_ENV):
            for step in ("mark", "delete"):
                with self.subTest(name=name, step=step), unittest.mock.patch.dict("os.environ", {name: "yes"}, clear=True):
                    with self.assertRaises(SystemExit) as caught:
                        pr.schedule_settings(step)
                    self.assertIn(f"{name} must be exactly true or false", str(caught.exception))
                    self.assertIn("nothing was run", str(caught.exception))

    def test_the_two_flags_are_independent(self):
        env = {"PACKAGE_RETENTION_APPLY": "true"}
        with unittest.mock.patch.dict("os.environ", env, clear=True):
            self.assertTrue(pr.schedule_settings()[1])
            self.assertFalse(pr.marking_apply())
        with unittest.mock.patch.dict("os.environ", {pr.MARKING_APPLY_ENV: "true"}, clear=True):
            self.assertFalse(pr.schedule_settings()[1])
            self.assertTrue(pr.marking_apply())

    def test_a_bad_marking_time_refuses_to_start(self):
        with unittest.mock.patch.dict("os.environ", {"PACKAGE_RETENTION_MARK_AT": "4:3x"}, clear=True):
            with self.assertRaises(SystemExit) as caught:
                pr.schedule_settings("mark")
        self.assertIn("PACKAGE_RETENTION_MARK_AT must be HH:MM", str(caught.exception))

    def test_the_marking_schedule_runs_the_mark_step_in_its_own_image(self):
        seen = []

        class Child:
            def __init__(self, argv):
                seen.append(argv)

            def wait(self, timeout):
                return 0

        with (
            unittest.mock.patch.object(pr.subprocess, "Popen", Child),
            unittest.mock.patch.object(pr, "log"),
            unittest.mock.patch.object(pr, "write_state"),
        ):
            self.assertEqual(pr.scheduled_run(True, 60, "mark"), 0)
            pr.scheduled_run(False, 60)
        self.assertEqual(seen[0][1:], [str(Path(pr.__file__).resolve()), "mark"])
        self.assertEqual(seen[0][0], sys.executable)  # no entrypoint.sh: Backend's image, Backend's own URL
        self.assertEqual(seen[1][0], pr.ENTRYPOINT)
        self.assertEqual(seen[1][-1], "run")

    def test_the_marking_run_is_logged_as_disabled_unless_the_flag_is_true(self):
        class Child:
            def __init__(self, argv):
                pass

            def wait(self, timeout):
                return 0

        ours, backends = pr.MARKING_APPLY_ENV, pr.BACKEND_MARKING_ENV
        for env, mode in (
            ({}, "mark-disabled"),
            ({ours: "true"}, "mark-disabled"),
            ({backends: "true"}, "mark-disabled"),
            ({ours: "true", backends: "true"}, "mark"),
        ):
            lines = []
            with (
                self.subTest(env),
                unittest.mock.patch.object(pr.subprocess, "Popen", Child),
                unittest.mock.patch.object(pr, "log", lambda what, **f: lines.append((what, f.get("mode")))),
                unittest.mock.patch.object(pr, "write_state"),
                unittest.mock.patch.dict("os.environ", env, clear=True),
            ):
                pr.scheduled_run(False, 60, "mark")
            self.assertEqual(lines, [("schedule_run", mode), ("schedule_done", mode)])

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
