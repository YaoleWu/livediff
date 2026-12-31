"""Regression checks for false matches and side effects during observation."""

import os
import subprocess
import sys
import types
import unittest
from functools import wraps
from pathlib import Path

from livediff.bindings import fingerprint, observe, runtime


def body(source, path="sample.py"):
    module = compile(source, path, "exec", dont_inherit=True)
    return next(c for c in module.co_consts if type(c) is types.CodeType)


class FingerprintTests(unittest.TestCase):
    def test_same_instructions_different_constant(self):
        old = body("def f(n): return n >= 1024")
        new = body("def f(n): return n >= 4096")
        self.assertEqual(old.co_code, new.co_code)
        self.assertNotEqual(fingerprint(old), fingerprint(new))

    def test_nested_code_and_location(self):
        source = "def f(x):\n    def g(y): return y + 1024\n    return g(x)"
        old = body(source)
        moved = body("# comment\n\n" + source, "other.py")
        self.assertEqual(fingerprint(old), fingerprint(moved))
        self.assertNotEqual(fingerprint(old), fingerprint(body(source.replace("1024", "4096"))))

    def test_types_and_sign_survive_encoding(self):
        code = body("def f(): return None")
        constants = [True, 1, 1.0, 1 + 0j, 0.0, -0.0, b"1", "1", (1,), frozenset({1})]
        self.assertEqual(
            len({fingerprint(code.replace(co_consts=(c,))) for c in constants}),
            len(constants),
        )

    def test_exception_table_and_call_signature(self):
        code = body("def f(x):\n    try: return 1 / x\n    except: return 0")
        self.assertNotEqual(fingerprint(code), fingerprint(code.replace(co_exceptiontable=b"")))
        self.assertNotEqual(fingerprint(code), fingerprint(code.replace(co_posonlyargcount=1)))

    def test_frozenset_order_across_hash_seeds(self):
        script = (
            "from livediff.bindings import fingerprint\n"
            "def f(x): return x[1:4] in {'red', 'green', 'blue', 'teal', 'orange'}\n"
            "print(fingerprint(f.__code__))"
        )
        results = [
            subprocess.check_output(
                [sys.executable, "-B", "-c", script],
                cwd=Path(__file__).resolve().parents[1],
                env={**os.environ, "PYTHONHASHSEED": seed},
                timeout=10,
            )
            for seed in ("1", "2")
        ]
        self.assertEqual(*results)

    def test_external_values_do_not_distinguish_code(self):
        old = body("LIMIT = 10\ndef f(x=1): return x >= LIMIT")
        new = body("LIMIT = 20\ndef f(x=2): return x >= LIMIT")
        self.assertEqual(fingerprint(old), fingerprint(new))


class ObserveTests(unittest.TestCase):
    def setUp(self):
        self.name = "_livediff_fixture_" + str(id(self))
        self.module = types.ModuleType(self.name)
        sys.modules[self.name] = self.module
        self.addCleanup(sys.modules.pop, self.name)

    def test_direct_and_class_bindings(self):
        class Policy:
            def check(self):
                return True

            @classmethod
            def from_config(cls):
                return cls

            @staticmethod
            def threshold():
                return 10

        self.module.Policy = Policy
        self.module.threshold = Policy.threshold
        for path, func in (
            ("threshold", Policy.threshold),
            ("Policy.check", Policy.check),
            ("Policy.from_config", Policy.from_config),
            ("Policy.threshold", Policy.threshold),
        ):
            self.assertEqual(
                observe(self.name, path),
                {"digest": fingerprint(func.__code__), "reason": None},
            )
        self.assertEqual(runtime()["optimize"], sys.flags.optimize)

    def test_missing_module_stays_missing(self):
        name = self.name + "_absent"
        self.assertEqual(observe(name, "f"), {"digest": None, "reason": "module_not_loaded"})
        self.assertNotIn(name, sys.modules)

    def test_no_dynamic_lookup_or_descriptor_calls(self):
        calls = []

        class Descriptor:
            def __get__(self, instance, owner):
                calls.append("descriptor")

        class Policy:
            check = Descriptor()

        class Meta(type):
            def __getattribute__(cls, key):
                calls.append("metaclass")

        self.module.__getattr__ = lambda key: calls.append("module")
        self.module.Policy = Policy
        self.module.Dynamic = Meta("Dynamic", (), {})
        self.assertEqual(observe(self.name, "missing")["reason"], "binding_not_found")
        self.assertEqual(observe(self.name, "Policy.check")["reason"], "unsupported_binding")
        self.assertEqual(observe(self.name, "Dynamic.check")["reason"], "unsupported_owner")
        self.assertEqual(calls, [])

    def test_wrapped_function_does_not_follow_original(self):
        def original():
            return True

        @wraps(original)
        def wrapper():
            return False

        self.module.current = wrapper
        self.assertEqual(observe(self.name, "current")["reason"], "wrapped_function")

    def test_custom_metadata_and_constants_are_not_invoked(self):
        calls = []

        class Unusual(dict):
            def items(self):
                calls.append("items")
                return []

            def __repr__(self):
                calls.append("repr")
                return ""

        def f():
            pass

        f.__dict__ = Unusual()
        f.__code__ = f.__code__.replace(co_consts=(Unusual(),))
        self.module.f = f
        self.assertEqual(observe(self.name, "f")["reason"], "unsupported_constant")
        self.assertEqual(calls, [])
