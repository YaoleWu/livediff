"""Pure, offline comparison of one target against an explicit roster."""

import re
from collections import Counter, defaultdict
from datetime import datetime

from .candidates import validate_target
from .snapshot import valid_worker


def _hex(value, lengths=(64,)):
    return (isinstance(value, str) and len(value) in lengths
            and re.fullmatch("[a-f0-9]+", value) is not None)


def _validate_patch(patch):
    if not isinstance(patch, dict) or patch.get("schema") != "livediff.patch.v1":
        raise ValueError("expected a livediff.patch.v1 document")
    if set(patch) != {"schema", "module", "qualname", "path", "runtime", "before", "after"}:
        raise ValueError("invalid patch fields")
    if not isinstance(patch["path"], str) or not patch["path"]:
        raise ValueError("missing patch source path")
    validate_target(patch.get("module"), patch.get("qualname"))
    for key in ("before", "after"):
        candidate = patch.get(key)
        if not (isinstance(candidate, dict) and set(candidate) == {"commit", "digest"}
                and _hex(candidate.get("digest"))
                and _hex(candidate.get("commit"), (40, 64))):
            raise ValueError(f"invalid {key} candidate")
    runtime = patch.get("runtime")
    if not (isinstance(runtime, dict) and set(runtime) == {"implementation", "version", "optimize"}
            and runtime.get("implementation") == "cpython"
            and isinstance(runtime.get("version"), str) and runtime["version"]
            and type(runtime.get("optimize")) is int and runtime["optimize"] in (0, 1, 2)):
        raise ValueError("invalid CPython runtime")


def _unobserved(worker, reason, **meta):
    return {"worker": worker, "status": "unobserved", "reason": reason, **meta}


def _classify(worker, samples, patch, owners):
    if not samples:
        return _unobserved(worker, "no_snapshot")
    if len(samples) > 1:
        return _unobserved(worker, "multiple_snapshots")
    sample = samples[0]
    if sample.get("schema") != "livediff.snapshot.v1":
        return _unobserved(worker, "invalid_snapshot")
    if any(sample.get(k) != patch[k] for k in ("module", "qualname")):
        return _unobserved(worker, "target_mismatch")

    digest, reason = sample.get("digest"), sample.get("reason")
    # Failed collection never fabricates target runtime or instance metadata.
    if digest is None and reason in (
        "permission_denied", "unsupported_interpreter", "worker_exited",
        "timeout", "debugger_unavailable", "skipped_after_denial",
    ):
        return _unobserved(worker, reason)
    instance, pid = sample.get("instance"), sample.get("pid")
    captured_at = sample.get("captured_at")
    try:
        time = datetime.fromisoformat(captured_at)
    except (ValueError, TypeError):
        return _unobserved(worker, "invalid_snapshot")
    if not (_hex(instance, (32,)) and type(pid) is int and pid > 0 and time.tzinfo):
        return _unobserved(worker, "invalid_snapshot")
    meta = {"pid": pid, "instance": instance, "captured_at": captured_at}
    if len(owners[instance]) != 1:
        return _unobserved(worker, "reused_instance", **meta)
    if digest is None:
        if not isinstance(reason, str) or not re.fullmatch("[a-z_]{1,64}", reason):
            reason = "invalid_snapshot"
        return _unobserved(worker, reason, **meta)
    runtime = sample.get("runtime")
    if (runtime != patch["runtime"] or type(runtime.get("optimize")) is not int):
        return _unobserved(worker, "runtime_mismatch", **meta)
    if not _hex(digest) or reason is not None:
        return _unobserved(worker, "invalid_snapshot", **meta)

    matches = [key for key in ("before", "after") if digest == patch[key]["digest"]]
    if len(matches) == 2:
        status, reason = "ambiguous", "same_candidate_code"
    elif not matches:
        status, reason = "other", "neither_candidate"
    else:
        status = matches[0]
    return {"worker": worker, "status": status, "reason": reason,
            "digest": digest, "matches": matches, **meta}


def compare(patch: dict, expected: list[str], snapshots: list[dict]) -> dict:
    """Count every expected worker once. An unreadable slot never disappears."""
    _validate_patch(patch)
    if not isinstance(expected, list) or not expected or not all(map(valid_worker, expected)):
        raise ValueError("expected must be a nonempty list of printable worker IDs")
    if len(set(expected)) != len(expected):
        raise ValueError("expected worker IDs must be unique")
    if not isinstance(snapshots, list):
        raise ValueError("snapshots must be an array")

    by_worker, owners = defaultdict(list), defaultdict(set)
    for sample in snapshots:
        if not isinstance(sample, dict) or not valid_worker(sample.get("worker")):
            raise ValueError("each snapshot needs a worker ID")
        by_worker[sample["worker"]].append(sample)
        if _hex(sample.get("instance"), (32,)):
            owners[sample["instance"]].add(sample["worker"])
    unexpected = sorted(set(by_worker) - set(expected))
    rows = [_classify(worker, by_worker[worker], patch, owners) for worker in expected]
    counts = Counter(row["status"] for row in rows)
    summary = {
        "expected": len(expected),
        "observed": len(expected) - counts["unobserved"],
        "classified": counts["before"] + counts["after"],
        "counts": {s: counts[s] for s in ("before", "after", "ambiguous", "other", "unobserved")},
        "mixed": bool(counts["before"] and counts["after"]),
        "all_after": counts["after"] == len(expected) and not unexpected,
        "unexpected": unexpected,
    }
    return {"schema": "livediff.report.v1", "patch": patch,
            "summary": summary, "workers": rows}
