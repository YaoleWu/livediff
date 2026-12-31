"""Exercise the Git-to-name path without importing either revision."""

from pathlib import Path
import tempfile
import unittest

from livediff.discovery import discover
from test_candidates import _fixture


class DiscoveryTests(unittest.TestCase):
    def inspect(self, old, new):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            _fixture(repo, old, new)
            (repo / "policy.py").write_text("invalid Python!", encoding="utf-8")
            return discover(repo, "HEAD^", "HEAD", "policy.py")

    def test_discover_named_changes(self):
        source = """LIMIT = 1024
class Policy:
    def allow(self, n):
        def check(x): return x >= 1024
        return check(n)
    def by_global(self, n): return n >= LIMIT
async def check(n=1024): return n
def removed(): pass
raise RuntimeError("must not execute")
"""
        other = "# comment\n" + source.replace("1024", "4096").replace("removed", "added")
        result = self.inspect(source, other)
        self.assertEqual(result["changed"], ["Policy.allow"])
        self.assertEqual(result["equal_bodies"], 2)
        self.assertEqual(result["added"], ["added"])
        self.assertEqual(result["removed"], ["removed"])
        self.assertIn("globals", result["scope"])

    def test_ambiguous_candidates_and_invalid_blobs(self):
        source = """@wrapped
def f(): pass
def g(): pass
g = other
if DEBUG:
    def h(): pass
def i(): pass
def i(): pass
"""
        result = self.inspect(source, "# after\n" + source)
        self.assertEqual(set(result["skipped"]), {"f", "g", "h", "i"})
        self.assertEqual(result["equal_bodies"], 0)
        with self.assertRaisesRegex(ValueError, "not compilable"):
            self.inspect(source, "return 42")
