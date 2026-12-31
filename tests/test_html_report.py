"""Check that the static report preserves evidence, even at the edges."""

from html import escape
import unittest

from livediff.bindings import runtime
from livediff.html_report import render_html
from livediff.rollout import compare_rollout


class HtmlReportTests(unittest.TestCase):
    def setUp(self):
        self.plan = {
            "schema": "livediff.plan.v1", "source_root": ".", "runtime": runtime(),
            "before": "a" * 40, "after": "b" * 40, "review": [], "targets": [],
        }

    def test_zero_targets_long_ids_and_untrusted_text(self):
        tag = '<img src="x" onerror="alert(1)">'
        worker = tag + "w" * 200
        path = "lib/unsafe&" + tag + ".py"
        self.plan["review"].append({"path": path, "reason": "file_added"})
        document = render_html(compare_rollout(self.plan, [worker], []))
        self.assertIn("No comparable functions", document)
        self.assertIn(escape(worker), document)
        self.assertIn(escape(path), document)
        self.assertNotIn("<img", document)
        self.assertNotIn("<script", document)

    def test_mixed_worker_counts_once_and_missing_cells_stay_visible(self):
        samples = []
        for name, letter in zip(("a", "b", "c", "d"), ("a", "b", "a", "b")):
            self.plan["targets"].append({
                "schema": "livediff.patch.v1", "path": "app.py", "module": "app",
                "qualname": name, "runtime": runtime(),
                "before": {"commit": self.plan["before"], "digest": "a" * 64},
                "after": {"commit": self.plan["after"], "digest": "b" * 64},
            })
            samples.append({
                "schema": "livediff.snapshot.v1", "worker": "one", "pid": 1, "instance": "1" * 32,
                "captured_at": "2026-12-31T12:00:00Z", "runtime": runtime(), "module": "app",
                "qualname": name, "digest": letter * 64, "reason": None,
            })
        document = render_html(compare_rollout(self.plan, ["one", "two"], samples))
        for text in ("1 worker still matches old code", "Mixed", "4 / 8", "app.d", "no_snapshot"):
            self.assertIn(text, document)

    def test_reject_single_function_report(self):
        with self.assertRaisesRegex(ValueError, "livediff.rollout.v1"):
            render_html({"schema": "livediff.report.v1"})
