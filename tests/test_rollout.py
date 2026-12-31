"""Guard against combining evidence from unrelated workers or incomplete plans."""

from copy import deepcopy
from datetime import datetime, timedelta
import unittest

from livediff import snapshot_plan
from livediff.bindings import fingerprint, runtime
from livediff.rollout import compare_rollout


def first():
    return 1


def second():
    return 2


def third():
    return 3


def patch(fn):
    return {
        "schema": "livediff.patch.v1", "path": "test_rollout.py",
        "module": __name__, "qualname": fn.__name__, "runtime": runtime(),
        "before": {"commit": "a" * 40, "digest": "a" * 64},
        "after": {"commit": "b" * 40, "digest": fingerprint(fn.__code__)},
    }


class RolloutTests(unittest.TestCase):
    def setUp(self):
        self.plan = {
            "schema": "livediff.plan.v1", "source_root": ".", "runtime": runtime(),
            "before": "a" * 40, "after": "b" * 40, "review": [],
            "targets": [patch(fn) for fn in (first, second, third)],
        }
        self.samples = snapshot_plan("a", self.plan)

    def test_positive_and_review_only_gates(self):
        result = compare_rollout(self.plan, ["a"], self.samples)
        self.assertTrue(result["summary"]["all_after"])
        self.assertEqual(result["summary"]["observed"], 3)
        self.plan["review"].append({"path": "other.py", "reason": "module_scope_changed"})
        result = compare_rollout(self.plan, ["a"], self.samples)
        self.assertFalse(result["summary"]["all_after"])
        self.assertTrue(result["summary"]["all_bindings_after"])
        self.assertEqual(result["workers"][0]["status"], "after")
        result = compare_rollout(dict(self.plan, targets=[], review=[]), ["a"], [])
        self.assertFalse(result["summary"]["all_after"])
        self.assertEqual(result["workers"][0]["reason"], "no_comparable_targets")

    def test_mixed_and_missing_cells_both_surface(self):
        self.samples[0]["digest"] = "a" * 64
        result = compare_rollout(self.plan, ["a", "b"], self.samples[:2])
        self.assertTrue(result["summary"]["mixed"])
        self.assertEqual(result["summary"]["checks"], 6)
        self.assertEqual(result["summary"]["observed"], 2)
        self.assertEqual(result["summary"]["workers_with_before"], ["a"])
        self.assertEqual(result["summary"]["unresolved_workers"], ["a", "b"])
        self.assertEqual(result["workers"][0]["status"], "mixed")
        self.assertEqual(result["workers"][0]["bindings"][2]["reason"], "no_snapshot")
        self.assertEqual(result["workers"][1]["status"], "unobserved")

    def test_generation_change_masks_matches_but_keeps_missing_reason(self):
        for replacement in ({"instance": "c" * 32}, {"pid": self.samples[0]["pid"] + 1}):
            records = [self.samples[0], dict(self.samples[1], **replacement)]
            row = compare_rollout(self.plan, ["a"], records)["workers"][0]
            self.assertEqual(row["reason"], "generation_changed")
            self.assertEqual(row["observed"], 0)
            self.assertEqual(row["bindings"][2]["reason"], "no_snapshot")
            self.assertNotIn("matches", row["bindings"][0])

    def test_duplicate_records_cannot_hide_reused_identity(self):
        # Two claimed worker IDs share one marker, including a duplicate slot for b.
        b = [dict(sample, worker="b", instance="f" * 32) for sample in self.samples]
        records = self.samples + b + [dict(self.samples[1], worker="b")]
        report = compare_rollout(self.plan, ["a", "b"], records)
        self.assertEqual(report["summary"]["observed"], 0)
        self.assertEqual(report["workers"][0]["reason"], "reused_instance")
        self.assertEqual(report["workers"][1]["bindings"][1]["reason"], "multiple_snapshots")

    def test_freshness_applies_to_each_cell(self):
        now = datetime.fromisoformat(self.samples[-1]["captured_at"])
        self.samples[0]["captured_at"] = (now - timedelta(seconds=120)).isoformat()
        report = compare_rollout(self.plan, ["a"], self.samples, max_age_seconds=60, now=now)
        self.assertFalse(report["summary"]["all_after"])
        self.assertEqual(report["workers"][0]["status"], "partial")
        self.assertEqual(report["workers"][0]["bindings"][0]["reason"], "stale_snapshot")

    def test_inconsistent_plan_or_out_of_scope_records(self):
        for change in ({"before": "d" * 40}, {"source_root": "src"}, {"runtime": dict(runtime(), optimize=False)},
                       {"targets": self.plan["targets"] * 2}):
            with self.assertRaises(ValueError):
                compare_rollout(dict(self.plan, **change), ["a"], self.samples)
        other = deepcopy(self.samples)
        other[0]["module"] = "wrong_module"
        with self.assertRaisesRegex(ValueError, "outside"):
            compare_rollout(self.plan, ["a"], other)
