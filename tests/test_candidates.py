"""Check the public Git-to-patch boundary with real commits and a dirty checkout."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from livediff.bindings import fingerprint, runtime
from livediff.candidates import _definition, prepare, validate_target


def _fixture(repo: Path, before: str, after: str) -> list[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)

    def git(*args):
        return subprocess.check_output(
            ["git", "-c", "user.name=LiveDiff fixture", "-c", "user.email=fixture@example.invalid",
             *args], cwd=repo, env=env
        ).decode().strip()

    git("init", "--quiet", "--template=")
    commits = []
    for text in (before, after):
        (repo / "policy.py").write_text(text, encoding="utf-8")
        git("add", "policy.py")
        git("commit", "--quiet", "-m", "fixture")
        commits.append(git("rev-parse", "HEAD"))
    return commits


class CandidateTests(unittest.TestCase):
    def test_compare_git_blobs_without_executing_or_checking_out(self):
        # Place the guard last so CPython keeps the preceding method code.
        source = """class Policy:
    @staticmethod
    def allowed(tokens):
        return tokens >= 1024
raise RuntimeError("must not run")
"""
        changed = source.replace("1024", "4096")
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            before, after = _fixture(repo, source, changed)
            dirty = repo / "policy.py"
            dirty.write_text("invalid Python!", encoding="utf-8")
            patch = prepare(directory, "HEAD^", "HEAD", "policy.py", "policy", "Policy.allowed")
            self.assertEqual(dirty.read_text(encoding="utf-8"), "invalid Python!")
            self.assertEqual(patch["before"]["commit"], before)
            self.assertEqual(patch["after"]["commit"], after)
            self.assertEqual(patch["runtime"], runtime())
            self.assertNotEqual(patch["before"]["digest"], patch["after"]["digest"])

            for ref, path in (("HEAD", "../policy.py"), ("--help", "policy.py"),
                              ("no-such-ref", "policy.py"), ("HEAD", "missing.py")):
                with self.subTest(ref=ref, path=path), self.assertRaises(ValueError):
                    prepare(directory, ref, "HEAD", path, "policy", "Policy.allowed")

    def test_only_a_global_changed(self):
        original = b"LIMIT = 1\nasync def allowed(n): return n >= LIMIT"
        updated = original.replace(b"1", b"2")
        self.assertEqual(
            fingerprint(_definition(original, "allowed")),
            fingerprint(_definition(updated, "allowed")),
        )

    def test_select_only_the_intended_method(self):
        source = b"""class A:
    def ok(self): return 1
class B:
    @classmethod
    def ok(cls): return 2
"""
        self.assertIn(2, _definition(source, "B.ok").co_consts)

    def test_reject_uncertain_definitions(self):
        for source in (
            b"def f(): pass\ndef f(): pass",
            b"def f(): pass\nif DEBUG: f = other",
            b"if DEBUG:\n def f(): pass",
            b"def f():\n class Local: pass",
            b"@custom\ndef f(): pass",
            b"def other(): pass",
            b"def f(: SECRET_SOURCE",
        ):
            with self.subTest(source=source), self.assertRaises(ValueError) as error:
                _definition(source, "f")
            self.assertNotIn("SECRET_SOURCE", str(error.exception))

    def test_only_dotted_identifiers(self):
        validate_target("package.policy", "Cache.method")
        for name in ("", "x()", "a..b", "a.<locals>.f", "if"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_target("policy", name)
