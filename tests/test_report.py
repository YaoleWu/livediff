"""A missing or ambiguous worker must never turn into a successful rollout."""

import importlib
import sys
import unittest
from datetime import datetime, timezone

from livediff import snapshot
from livediff.report import compare


def target():
    return True


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.sample = snapshot("a", __name__, "target")
        self.patch = {
            "schema": "livediff.patch.v1", "path": "test_report.py",
            "module": __name__, "qualname": "target", "runtime": self.sample["runtime"],
            "before": {"commit": "a" * 40, "digest": "a" * 64},
            "after": {"commit": "b" * 40, "digest": self.sample["digest"]},
        }

    def test_gate_requires_exact_roster(self):
        positive = compare(self.patch, ["a"], [self.sample])
        self.assertTrue(positive["summary"]["all_after"])
        for ids, samples in [
            (["a", "b"], [self.sample]), (["a"], [self.sample, self.sample]),
            (["a"], [self.sample, dict(self.sample, worker="extra", instance="f" * 32)]),
        ]:
            result = compare(self.patch, ids, samples)
            self.assertFalse(result["summary"]["all_after"])
            self.assertEqual(len(result["workers"]), len(ids))
        for ids in ([], ["a", "a"], ["a\n"]):
            with self.assertRaises(ValueError):
                compare(self.patch, ids, [self.sample])

    def test_reloading_observer_does_not_create_another_process(self):
        importlib.reload(sys.modules["livediff.snapshot"])
        second = snapshot("b", __name__, "target")
        result = compare(self.patch, ["a", "b"], [self.sample, second])
        self.assertFalse(result["summary"]["all_after"])
        self.assertEqual([r["reason"] for r in result["workers"]], ["reused_instance"] * 2)

    def test_incompatible_or_missing_evidence(self):
        for changes, reason in [
            ({"module": "another"}, "target_mismatch"),
            ({"runtime": dict(self.sample["runtime"], version="3.0")}, "runtime_mismatch"),
            ({"digest": None, "reason": "permission_denied"}, "permission_denied"),
            ({"digest": "abcd"}, "invalid_snapshot"),
            ({"captured_at": "yesterday"}, "invalid_snapshot"),
            ({"digest": "b" * 64}, "neither_candidate"),
        ]:
            with self.subTest(reason=reason):
                report = compare(self.patch, ["a"], [dict(self.sample, **changes)])
                self.assertEqual(report["workers"][0]["reason"], reason)
                self.assertFalse(report["summary"]["all_after"])
                self.assertEqual(report["summary"]["classified"], 0)
                self.assertEqual(report["summary"]["observed"], int(reason == "neither_candidate"))

    def test_contradictory_or_malformed_patch_is_rejected(self):
        before = self.patch["before"]
        for changes in [
            {"before": dict(before, commit=self.patch["after"]["commit"])},
            {"before": dict(before, commit="a" * 64)},
            {"path": "../other.py"},
            {"runtime": dict(self.patch["runtime"], version="unknown")},
            {"runtime": dict(self.patch["runtime"], optimize=False)},
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                compare(dict(self.patch, **changes), ["a"], [self.sample])
        repeated = dict(self.patch, before=self.patch["after"])
        report = compare(repeated, ["a"], [self.sample])
        self.assertEqual(report["workers"][0]["status"], "ambiguous")
        self.assertFalse(report["summary"]["all_after"])

    def test_incomplete_or_conflicting_capture_never_passes(self):
        for key in self.sample:
            record = self.sample.copy()
            del record[key]
            with self.subTest(missing=key):
                if key == "worker":
                    with self.assertRaises(ValueError):
                        compare(self.patch, ["a"], [record])
                else:
                    row = compare(self.patch, ["a"], [record])["workers"][0]
                    self.assertEqual(row["status"], "unobserved")
        for changes in [
            {"reason": "permission_denied"}, {"status": "after"}, {"pid": True},
            {"runtime": dict(self.sample["runtime"], optimize=False)},
            {"reason": []}, {"digest": []}, {"runtime": None},
        ]:
            with self.subTest(changes=changes):
                report = compare(self.patch, ["a"], [dict(self.sample, **changes)])
                self.assertFalse(report["summary"]["all_after"])
                self.assertEqual(report["workers"][0]["status"], "unobserved")

    def test_invalid_dates_do_not_create_an_observation_window(self):
        for value in [
            None, 42, "2026-01-01T00:00:00", "2026-02-29T12:00:00Z",
            "2026-01-01?12:00:00Z", "2026-01-01T00:00:00+02:65",
            "0001-01-01T00:00:00+01:00", "9999-12-31T23:59:59-01:00",
        ]:
            with self.subTest(value=value):
                report = compare(self.patch, ["a"], [dict(self.sample, captured_at=value)])
                self.assertEqual(report["workers"][0]["reason"], "invalid_snapshot")
                self.assertIsNone(report["summary"]["window"]["first"])

    def test_freshness_requires_an_explicit_positive_limit(self):
        for limit in [0, -1, False, True, 1.0, "30"]:
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                compare(self.patch, ["a"], [self.sample], max_age_seconds=limit)
        for now in ["now", datetime(2026, 1, 1)]:
            with self.subTest(now=now), self.assertRaises(ValueError):
                compare(self.patch, ["a"], [self.sample], now=now)
        sample = dict(self.sample, captured_at="2000-01-01T00:00:00Z")
        replay = compare(self.patch, ["a"], [sample])
        later = datetime(2040, 1, 1, tzinfo=timezone.utc)
        self.assertEqual(replay, compare(self.patch, ["a"], [sample], now=later))
        self.assertTrue(replay["summary"]["all_after"])
        self.assertIsNone(replay["summary"]["window"]["max_age_seconds"])

    def test_age_boundary_and_clock_skew_are_decided_to_the_microsecond(self):
        now = datetime.fromisoformat("2026-05-01T08:01:00+08:00")
        for captured_at, reason in [
            ("2026-05-01T00:00:00Z", None),
            ("2026-05-01T00:01:00Z", None),
            ("2026-04-30T23:59:59.999999Z", "stale_snapshot"),
            ("2026-05-01T00:01:00.000001Z", "future_snapshot"),
        ]:
            with self.subTest(captured_at=captured_at):
                report = compare(self.patch, ["a"], [dict(self.sample, captured_at=captured_at)],
                                 max_age_seconds=60, now=now)
                self.assertEqual(report["workers"][0]["reason"], reason)
                self.assertEqual(report["summary"]["all_after"], reason is None)
                self.assertEqual(report["summary"]["observed"], int(reason is None))

    def test_window_orders_by_instant_and_includes_dated_failures(self):
        first = dict(self.sample, captured_at="2026-01-01T08:00:00+08:00")
        last = dict(self.sample, worker="b", instance="b" * 32,
                    captured_at="2025-12-31T20:01:00-04:00")
        now = datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc)
        report = compare(self.patch, ["b", "a", "c"], [first, last], max_age_seconds=30, now=now)
        self.assertEqual(report["summary"]["window"], {
            "first": "2026-01-01T00:00:00+00:00", "last": "2026-01-01T00:01:00+00:00",
            "max_age_seconds": 30,
        })
        self.assertEqual([w["reason"] for w in report["workers"]], [None, "stale_snapshot", "no_snapshot"])

    def test_denial_needs_no_fabricated_clock_or_instance(self):
        record = {k: self.sample[k] for k in ("schema", "module", "qualname", "worker")}
        record.update(digest=None, reason="permission_denied")
        report = compare(self.patch, ["a"], [record], max_age_seconds=30)
        self.assertEqual(report["workers"][0]["reason"], "permission_denied")
        self.assertEqual(report["summary"]["window"], {
            "first": None, "last": None, "max_age_seconds": 30,
        })
