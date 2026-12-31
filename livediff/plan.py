"""Plan body checks across two complete Git trees, retaining uncovered changes."""

import ast
from collections import defaultdict
from copy import copy
import keyword

from .bindings import fingerprint, runtime
from .candidates import _FUNCTIONS, _compile_blob, _git, _resolve, _select, _validate_source
from .discovery import _names


def _changes(repo, before, after):
    # NUL separators preserve arbitrary filenames. Disabling rename heuristics
    # keeps both sides of a moved import visible as separate review items.
    raw = _git(
        repo, "diff-tree", "--no-commit-id", "--raw", "--no-abbrev", "-r", "-z",
        "--no-renames", "--no-ext-diff", "--no-textconv", "--ignore-submodules=none",
        before, after, "--",
    )
    fields = iter(raw.split(b"\0")[:-1])
    for header, path in zip(fields, fields, strict=True):
        old_mode, new_mode, left, right, status = header[1:].decode("ascii").split()
        yield path.decode("utf-8", "backslashreplace"), old_mode, new_mode, left, right, status


def _module(path, prefix):
    parts = path.removeprefix(prefix).removesuffix(".py").split("/")
    if parts[-1] == "__init__":
        parts.pop()
    if not parts or not all(part.isidentifier() and not keyword.iskeyword(part) for part in parts):
        return None
    return ".".join(parts)


def _outline(tree, shared):
    """Split the syntax into scope state, definition headers and whole declarations."""
    scopes, headers, declarations = (defaultdict(list) for _ in range(3))

    def visit(owner, scope):
        prefix = scope + "." if scope else ""
        for node in owner.body:
            if not isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
                text = ast.dump(node)
                scopes[scope].append(text)
                # Conditional definitions are part of the enclosing statement.
                for name in _names(node, prefix):
                    declarations[name].append(text)
                continue
            name = prefix + node.name
            header = copy(node)
            header.body = []
            if isinstance(node, ast.ClassDef):
                scopes[scope].append(("class", name))
                scopes[name].append(ast.dump(header))
                visit(node, name)
            else:
                # Retain order relative to other statements. Additions/removals
                # have their own review entries and need no extra scope warning.
                if name in shared:
                    scopes[scope].append(("function", name))
                headers[name].append(ast.dump(header))
                declarations[name].append(ast.dump(node))

    visit(tree, "")
    return scopes, headers, declarations


def _compare_file(result, path, module, old, new):
    def review(reason, name):
        item = {"path": path, "reason": reason}
        if name:
            item["qualname"] = name
        result["review"].append(item)

    # Ignore layout and comments, even in definitions we cannot inspect.
    if ast.dump(old[0]) == ast.dump(new[0]):
        return
    before, after = set(_names(old[0])), set(_names(new[0]))
    shared = before & after
    left, old_headers, old_defs = _outline(old[0], shared)
    right, new_headers, new_defs = _outline(new[0], shared)
    for scope in sorted(left.keys() | right.keys()):
        if left[scope] != right[scope]:
            review("class_scope_changed" if scope else "module_scope_changed", scope)
    for name in sorted(before - after):
        review("definition_removed", name)
    for name in sorted(after - before):
        review("definition_added", name)
    for name in sorted(shared):
        header_changed = old_headers[name] != new_headers[name]
        if header_changed:
            review("function_header_changed", name)
        try:
            a = fingerprint(_select(*old, name))
            b = fingerprint(_select(*new, name))
        except ValueError:
            if old_defs[name] != new_defs[name]:
                review("unsupported_definition", name)
            continue
        if a == b:
            if old_defs[name] != new_defs[name] and not header_changed:
                review("same_candidate_code", name)
            continue
        result["targets"].append({
            "schema": "livediff.patch.v1", "path": path, "module": module,
            "qualname": name, "runtime": result["runtime"],
            "before": {"commit": result["before"], "digest": a},
            "after": {"commit": result["after"], "digest": b},
        })


def plan(repo: str, before: str, after: str, source_root: str = ".") -> dict:
    """Map modified .py files to imports, accounting for the rest of the diff."""
    _validate_source(repo, "__init__.py" if source_root == "." else source_root)
    prefix = "" if source_root == "." else source_root + "/"
    before, after = _resolve(repo, before), _resolve(repo, after)
    result = {
        "schema": "livediff.plan.v1", "before": before, "after": after,
        "runtime": runtime(), "source_root": source_root, "targets": [], "review": [],
    }
    by_module = defaultdict(list)
    for path, old_mode, new_mode, left, right, status in _changes(repo, before, after):
        if status in ("A", "D"):
            reason = "file_added" if status == "A" else "file_removed"
        elif not (old_mode.startswith("100") and new_mode.startswith("100")):
            reason = "non_regular_file"
        elif not path.endswith(".py"):
            reason = "non_python"
        elif not path.startswith(prefix):
            reason = "outside_source_root"
        elif (module := _module(path, prefix)) is None:
            reason = "unmappable_module"
        else:
            by_module[module].append((path, left, right))
            if old_mode == new_mode:
                continue
            reason = "file_mode_changed"
        result["review"].append({"path": path, "reason": reason})

    for module, files in by_module.items():
        if len(files) != 1:
            for path, _, _ in files:
                result["review"].append({"path": path, "reason": "module_collision"})
            continue
        path, left, right = files[0]
        try:
            blobs = [_git(repo, "cat-file", "blob", oid) for oid in (left, right)]
        except ValueError:
            result["review"].append({"path": path, "reason": "blob_unavailable"})
            continue
        try:
            old, new = map(_compile_blob, blobs)
        except ValueError:
            result["review"].append({"path": path, "reason": "compile_failed"})
            continue
        _compare_file(result, path, module, old, new)

    result["targets"].sort(key=lambda t: (t["path"], t["qualname"]))
    result["review"].sort(key=lambda r: (r["path"], r.get("qualname", ""), r["reason"]))
    return result
