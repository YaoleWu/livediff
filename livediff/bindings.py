"""In-process evidence for one current binding. Keep this file standalone."""

import hashlib
import struct
import sys
import types


def runtime() -> dict:
    """Compiler context required for a like-for-like comparison."""
    return {
        "implementation": sys.implementation.name,
        "version": sys.version.split()[0],
        "optimize": sys.flags.optimize,
    }


def _freeze(value) -> tuple:
    """Canonical, sortable records of exact built-in types only."""
    kind = type(value)
    if kind is types.CodeType:
        # Deliberately omit paths, first line numbers and source position tables.
        fields = (
            value.co_name, value.co_qualname, value.co_argcount,
            value.co_posonlyargcount, value.co_kwonlyargcount, value.co_nlocals,
            value.co_stacksize, value.co_flags, value.co_code, value.co_consts,
            value.co_names, value.co_varnames, value.co_freevars,
            value.co_cellvars, value.co_exceptiontable,
        )
        return ("code", _freeze(fields))
    if kind is tuple:
        return ("tuple", tuple(map(_freeze, value)))
    if kind is frozenset:
        return ("frozenset", tuple(sorted(map(_freeze, value))))
    if kind is slice:
        return ("slice", _freeze((value.start, value.stop, value.step)))
    if value is None or value is Ellipsis:
        return (kind.__name__,)
    if kind is str or kind is bytes or kind is bool:
        return (kind.__name__, value)
    if kind is int:
        return ("int", hex(value))  # Independent of the decimal digit limit.
    if kind is float:
        return ("float", struct.pack(">d", value))
    if kind is complex:
        return ("complex", struct.pack(">dd", value.real, value.imag))
    # Manually constructed code objects can contain arbitrary Python objects.
    # Never call their repr, comparison methods, or serialization hooks.
    raise ValueError("unsupported constant type")


def fingerprint(code: types.CodeType) -> str:
    """Hash a function body, including its nested code, without executing it."""
    if type(code) is not types.CodeType:
        raise TypeError("expected a code object")
    return hashlib.sha256(ascii(_freeze(code)).encode("ascii")).hexdigest()


_MISSING = object()


def _lookup(namespace, name):
    # A dict can have non-string keys whose __eq__ would run during dict.get().
    if type(namespace) is types.MappingProxyType:
        items = namespace.items()
    else:
        items = dict.items(namespace)  # Bypass a function's dict subclass.
    for key, value in items:
        if type(key) is str and key == name:
            return value
    return _MISSING


def _missing(reason: str) -> dict:
    return {"digest": None, "reason": reason}


def observe(module: str, qualname: str) -> dict:
    """Read only a direct module or class binding, never aliases or old frames."""
    if type(module) is not str or type(qualname) is not str:
        return _missing("invalid_target")
    if not all(part.isidentifier() for part in (module + "." + qualname).split(".")):
        return _missing("invalid_target")

    try:
        if type(sys.modules) is not dict:
            return _missing("unsupported_module")
        owner = _lookup(sys.modules, module)
        if owner is _MISSING or owner is None:
            return _missing("module_not_loaded")
        if type(owner) is not types.ModuleType:
            return _missing("unsupported_module")

        *classes, name = qualname.split(".")
        for segment in classes:
            owner = _lookup(owner.__dict__, segment)
            if owner is _MISSING:
                return _missing("binding_not_found")
            if type(owner) is not type:
                return _missing("unsupported_owner")

        binding = _lookup(owner.__dict__, name)
        if binding is _MISSING:
            return _missing("binding_not_found")
        if classes and (type(binding) is staticmethod or type(binding) is classmethod):
            binding = binding.__func__
        if type(binding) is not types.FunctionType:
            return _missing("unsupported_binding")
        if _lookup(binding.__dict__, "__wrapped__") is not _MISSING:
            return _missing("wrapped_function")

        code = binding.__code__
        try:
            digest = fingerprint(code)
        except ValueError:
            return _missing("unsupported_constant")
        return {"digest": digest, "reason": None}
    except Exception:
        # For example, a namespace may change during iteration or an audit
        # hook may deny access. Never forward application exception details.
        return _missing("observation_failed")
