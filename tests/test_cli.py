"""Exercise the public CLI, the actual demo processes and offline replay."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from livediff.lab import _verify_reports


def cli(*args, code=0, env=None):
    completed = subprocess.run(
        [sys.executable, "-B", "-m", "livediff", *args],
        env=env, capture_output=True, text=True, timeout=30,
    )
    if completed.returncode != code:
        raise AssertionError((completed.returncode, completed.stderr, completed.stdout))
    return json.loads(completed.stdout)


class EndToEndTests(unittest.TestCase):
    def test_real_workers_and_replay(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp, "demo")
            lab = cli("demo", "--export", out, "--json")
            self.assertTrue(lab["verified"])
            self.assertEqual(lab["mode"], "voluntary")
            answers = list(lab["responses"].values())
            self.assertEqual(len({s["pid"] for s in answers}), 3)
            self.assertEqual(len({s["file_sha256"] for s in answers}), 1)
            for target in ("can_reuse", "via_global"):
                self.assertEqual([s[target] for s in answers], [True, False, False])
            for prefix, key in (("", "report"), ("control-", "global_control")):
                report = cli("check", "--expected", out / "expected.json",
                             "--patch", out / f"{prefix}patch.json",
                             "--snapshots", out / f"{prefix}snapshots.json",
                             "--require-after", "--json", code=1)
                self.assertEqual(report, lab[key])
            rollout = cli("check", "--plan", out / "plan.json", "--expected", out / "expected.json",
                          "--snapshots", out / "rollout-snapshots.json", "--require-after", "--json", code=1)
            self.assertEqual(rollout, lab["rollout"])
            self.assertEqual([s["billable"] for s in answers], [1024, 1024, 0])
            self.assertEqual([w["status"] for w in rollout["workers"]],
                             ["before", "mixed", "after", "unobserved", "unobserved"])
            self.assertEqual([c["status"] for c in rollout["workers"][1]["bindings"]],
                             ["before", "after"])
            self.assertEqual(rollout["summary"]["observed"], 6)
            self.assertEqual(rollout["summary"]["checks"], 10)
            self.assertEqual(lab["report"]["summary"]["expected"], 5)
            self.assertTrue(lab["report"]["summary"]["mixed"])
            self.assertEqual(lab["global_control"]["summary"]["counts"]["ambiguous"], 3)

            # Preserve the same worker summaries while breaking one observation.
            for cell in (rollout["workers"][3]["bindings"][0], lab["global_control"]["workers"][3]):
                with self.subTest(target=cell.get("qualname", "via_global")):
                    cell["reason"] = "binding_not_found"
                    self.assertFalse(_verify_reports(lab["report"], lab["global_control"], rollout))
                    cell["reason"] = "module_not_loaded"
            budget, policy = rollout["workers"][1]["bindings"]
            budget["status"], policy["status"] = policy["status"], budget["status"]
            self.assertFalse(_verify_reports(lab["report"], lab["global_control"], rollout))

    def test_disabled_debugger_has_no_fallback(self):
        # The explicit opt-out prevents any debug request, on every Python version.
        lab = cli("demo", "--remote", "--json", code=1,
                  env={**os.environ, "PYTHON_DISABLE_REMOTE_DEBUG": "1"})
        self.assertFalse(lab["verified"])
        self.assertEqual(lab["report"]["summary"]["observed"], 0)
        self.assertEqual(lab["report"]["workers"][0]["reason"], "debugger_unavailable")
