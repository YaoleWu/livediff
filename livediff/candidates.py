"""Compile a single named Python definition from two local Git commits."""

import ast
import keyword
import os
import re
import subprocess
import sys
import warnings
from types import CodeType

from .bindings import fingerprint, runtime


def validate_target(module: str, qualname: str) -> None:
    """Accept dotted Python names only, never expressions or object lookups."""
    for label, value in (("module", module), ("qualname", qualname)):
        if not isinstance(value, str) or not all(
            part.isidentifier() and not keyword.iskeyword(part) for part in value.split(".")
        ):
            raise ValueError(f"{label} must be a dotted Python name")


def _git(repo, *args: str) -> bytes:
    # Respect the explicitly named repo even when invoked from another Git hook.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_NO_REPLACE_OBJECTS="1")
    try:
        return subprocess.run(
            ["git", *args], cwd=repo, env=env, check=True, timeout=15,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        ).stdout
    except FileNotFoundError:
        raise ValueError("Git or the repository directory is missing") from None
    except (OSError, subprocess.SubprocessError):
        # Never include Git diagnostics or source text in the agent response.
        raise ValueError("cannot read local Git repository, revision or blob") from None


def _resolve(repo, ref: str) -> str:
    if not isinstance(ref, str) or not ref or ref.startswith("-") or ":" in ref or "\0" in ref:
        raise ValueError("expected a local commit reference")
    oid = _git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")
    if not re.fullmatch(rb"[0-9a-f]{40}(?:[0-9a-f]{24})?\n", oid):
        raise ValueError("revision did not resolve to one commit")
    return oid.strip().decode("ascii")


_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_SCOPES = (*_FUNCTIONS, ast.ClassDef)


def _bindings(node: ast.AST, name: str):
    """Find competing declarations in this scope, including conditional ones."""
    if isinstance(node, _SCOPES):
        if node.name == name:
            yield node
        return  # Never count locals of another function or members of another class.
    if isinstance(node, ast.Lambda):
        return
    if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load) and node.id == name:
        yield node
    if isinstance(node, ast.alias) and (node.asname or node.name.split(".")[0]) == name:
        yield node
    if isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name == name:
        yield node
    if isinstance(node, ast.MatchMapping) and node.rest == name:
        yield node
    for child in ast.iter_child_nodes(node):
        yield from _bindings(child, name)


def _compile_blob(source: bytes) -> tuple[ast.Module, CodeType]:
    # Use bytes to honor the blob's encoding cookie. Suppress diagnostics that
    # might otherwise print a line of the candidate source into a client log.
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            scope = compile(source, "<blob>", "exec", ast.PyCF_ONLY_AST, dont_inherit=True)
            code = compile(source, "<blob>", "exec", dont_inherit=True, optimize=sys.flags.optimize)
    except (SyntaxError, UnicodeError, ValueError, OverflowError, RecursionError):
        raise ValueError("candidate is not compilable on this interpreter") from None

    return scope, code


def _definition(source: bytes, qualname: str) -> CodeType:
    return _select(*_compile_blob(source), qualname)


def _select(scope: ast.Module, code: CodeType, qualname: str) -> CodeType:
    parts = qualname.split(".")
    for index, name in enumerate(parts):
        leaf = index == len(parts) - 1
        matches = [item for stmt in scope.body for item in _bindings(stmt, name)]
        if len(matches) != 1 or matches[0] not in scope.body:
            raise ValueError("expected one direct definition without rebinding")
        node = matches[0]
        if not isinstance(node, _FUNCTIONS if leaf else ast.ClassDef):
            raise ValueError("expected a module function or a class method")
        if leaf and any(isinstance(child, ast.ClassDef) for child in ast.walk(node)):
            # Newer CPython versions embed __firstlineno__ in class body code.
            raise ValueError("function-local classes can encode source line numbers")
        decorators = node.decorator_list
        if decorators and not (
            leaf and index > 0 and len(decorators) == 1
            and isinstance(decorators[0], ast.Name)
            and decorators[0].id in {"classmethod", "staticmethod"}
        ):
            raise ValueError("unsupported decorator on target or enclosing class")
        children = [c for c in code.co_consts if isinstance(c, CodeType) and c.co_name == name]
        if len(children) != 1:
            raise ValueError("cannot isolate one code object for this definition")
        scope, code = node, children[0]
    if code.co_qualname != qualname:
        raise ValueError("compiled name does not match target")
    return code


def _validate_path(path):
    if not isinstance(path, str) or not path.isprintable() or "\\" in path or any(
        part in ("", ".", "..") for part in path.split("/")
    ):
        raise ValueError("path must be relative to the repository root")


def _validate_source(repo, path):
    _validate_path(path)
    if not isinstance(repo, (str, os.PathLike)):
        raise ValueError("expected a repository path")
    if _git(repo, "rev-parse", "--show-prefix") != b"\n":
        raise ValueError("repo must be the repository root")


def prepare(repo: str, before: str, after: str, path: str, module: str, qualname: str) -> dict:
    """Pin both revisions, then compile their raw blobs without imports or checkout."""
    validate_target(module, qualname)
    _validate_source(repo, path)

    patch = {
        "schema": "livediff.patch.v1",
        "path": path,
        "module": module,
        "qualname": qualname,
        "runtime": runtime(),
    }
    for side, ref in (("before", before), ("after", after)):
        try:
            patch[side] = {"commit": _resolve(repo, ref)}
        except ValueError as exc:
            raise ValueError(f"{side}: {exc}") from None
    for side in ("before", "after"):
        candidate = patch[side]
        try:
            source = _git(repo, "cat-file", "blob", f"{candidate['commit']}:{path}")
            candidate["digest"] = fingerprint(_definition(source, qualname))
        except ValueError as exc:
            raise ValueError(f"{side}: {exc}") from None
    return patch
