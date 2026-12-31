"""A missing or ambiguous worker must never turn into a successful rollout."""

import importlib
import sys
import unittest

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
