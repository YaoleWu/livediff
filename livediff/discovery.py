"""Find named Python bodies worth checking against worker snapshots."""

import ast

from .bindings import fingerprint, runtime
from .candidates import _compile_blob, _git, _resolve, _select, _validate_source


def _names(node, prefix=""):
    """Include conditional declarations for reporting, but never function locals."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield prefix + child.name
        elif isinstance(child, ast.ClassDef):
            yield from _names(child, prefix + child.name + ".")
        elif not isinstance(child, ast.expr):
            yield from _names(child, prefix)


def discover(repo, before, after, path):
    """Compare declared bodies in two blobs. No import, module inference or live check."""
    _validate_source(repo, path)
    if not path.endswith(".py"):
        raise ValueError("expected a .py file")

    left, right = _resolve(repo, before), _resolve(repo, after)
    old = _compile_blob(_git(repo, "cat-file", "blob", f"{left}:{path}"))
    new = _compile_blob(_git(repo, "cat-file", "blob", f"{right}:{path}"))
    names, targets = set(_names(old[0])), set(_names(new[0]))
    changed, skipped = [], {}
    shared = names & targets
    for name in sorted(shared):
        try:
            if fingerprint(_select(*old, name)) != fingerprint(_select(*new, name)):
                changed.append(name)
        except ValueError as exc:
            skipped[name] = str(exc)
    return {
        "schema": "livediff.discovery.v1", "path": path, "runtime": runtime(),
        "before": left, "after": right, "changed": changed,
        "added": sorted(targets - names), "removed": sorted(names - targets),
        "skipped": skipped, "equal_bodies": len(shared) - len(changed) - len(skipped),
        "scope": "Declared function code only. Defaults, globals and runtime bindings are unverified.",
    }
