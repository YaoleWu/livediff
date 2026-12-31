"""Exercise planning against committed trees, including unrelated file types."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from livediff.candidates import _compile_blob, prepare
from livediff.plan import plan


class PlanTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.git("init", "--quiet", "--template=")

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        subprocess.run(
            ["git", "-c", "user.name=LiveDiff fixture", "-c", "user.email=fixture@example.invalid",
             *args], cwd=self.repo, env=env, check=True,
        )

    def commit(self, changes):
        for filename, content in changes.items():
            dest = self.repo / filename
            dest.parent.mkdir(exist_ok=True, parents=True)
            if content is None:
                dest.unlink()
            else:
                dest.write_text(content, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "--quiet", "-m", "fixture")

    def test_two_modules_include_headers_and_scope_changes(self):
        main = """LIMIT = 1
class Policy:
    factor = 1
    def allowed(self, n: int = 1): return n >= 1
    def unchanged(self): return LIMIT
async def free(): return 1
raise RuntimeError('never execute')
"""
        self.commit({"src/pkg/policy.py": main, "src/pkg/__init__.py": "def f(): return 1"})
        self.commit({"src/pkg/policy.py": main.replace("1", "2").replace("int", "float"),
                     "src/pkg/__init__.py": "def f(): return 2"})
        (self.repo / "src/pkg/policy.py").write_text("invalid working tree", encoding="utf-8")
        with patch("livediff.plan._compile_blob", wraps=_compile_blob) as compile_blob:
            result = plan(self.repo, "HEAD^", "HEAD", "src")
        self.assertEqual(compile_blob.call_count, 4)  # One pair per file, even with three defs.
        self.assertEqual([(p["module"], p["qualname"]) for p in result["targets"]], [
            ("pkg", "f"), ("pkg.policy", "Policy.allowed"), ("pkg.policy", "free"),
        ])
        for target in result["targets"]:
            self.assertEqual(target, prepare(
                self.repo, "HEAD^", "HEAD", target["path"], target["module"], target["qualname"]
            ))
        self.assertEqual(
            {(r["reason"], r.get("qualname")) for r in result["review"]},
            {("module_scope_changed", None), ("class_scope_changed", "Policy"),
             ("function_header_changed", "Policy.allowed")},
        )

    def test_no_silent_skips_or_comment_noise(self):
        old = """@wrapped
def decorated(): return 1
if DEBUG:
    def debug(): return 1
def header(n: int = 1): return n
def removed(): return 1
"""
        new = old.replace("1", "2").replace("removed", "added")
        self.commit({"app.py": old, "comments.py": old})
        self.commit({"app.py": new, "comments.py": "# new comment\n" + old})
        result = plan(self.repo, "HEAD^", "HEAD")
        self.assertEqual(result["targets"], [])
        self.assertTrue(all(r["path"] == "app.py" for r in result["review"]))
        self.assertEqual(
            {(r["reason"], r.get("qualname")) for r in result["review"]},
            {("module_scope_changed", None), ("unsupported_definition", "debug"),
             ("unsupported_definition", "decorated"), ("function_header_changed", "header"),
             ("definition_added", "added"), ("definition_removed", "removed")},
        )

    def test_unmapped_paths_and_broken_syntax_are_visible(self):
        reasons = {
            "README.md": "non_python", "src_other/other.py": "outside_source_root",
            "src/not.a.module.py": "unmappable_module", "src/__init__.py": "unmappable_module",
            "src/broken.py": "compile_failed", "src/service.py": "module_collision",
            "src/service/__init__.py": "module_collision",
        }
        self.commit({**dict.fromkeys(reasons, "def f(): return 1"), "src/old.py": "pass"})
        self.commit({**dict.fromkeys(reasons, "def f(): return 2"), "src/broken.py": "bad syntax",
                     "src/old.py": None, "src/new.py": "pass"})
        result = plan(self.repo, "HEAD^", "HEAD", "src")
        self.assertEqual(result["targets"], [])
        self.assertEqual({r["path"]: r["reason"] for r in result["review"]}, {
            **reasons, "src/old.py": "file_removed", "src/new.py": "file_added",
        })
        with self.assertRaises(ValueError):
            plan(self.repo, "HEAD^", "HEAD", "../src")
        with self.assertRaises(ValueError):
            plan(self.repo, "nonexistent", "HEAD")
