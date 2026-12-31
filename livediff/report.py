"""Comparison of one target against an explicit roster, with optional freshness."""

import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from .candidates import _validate_path, validate_target
from .snapshot import valid_worker


_ATTEMPT_FIELDS = {"schema", "worker", "module", "qualname", "digest", "reason"}
_CAPTURE_FIELDS = _ATTEMPT_FIELDS | {"instance", "pid", "captured_at", "runtime"}
_COLLECTION_FAILURES = (
    "permission_denied", "unsupported_interpreter", "worker_exited",
    "timeout", "debugger_unavailable", "skipped_after_denial",
)
# Reject missing precision, offset normalization (e.g. +01:65), and arbitrary
# separators accepted by datetime.fromisoformat. Never assume the local zone.
_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-5][0-9])"
)


def _hex(value, lengths=(64,)):
    return (isinstance(value, str) and len(value) in lengths
            and re.fullmatch("[a-f0-9]+", value) is not None)


def _validate_patch(patch):
    if not isinstance(patch, dict) or patch.get("schema") != "livediff.patch.v1":
        raise ValueError("expected a livediff.patch.v1 document")
    if set(patch) != {"schema", "module", "qualname", "path", "runtime", "before", "after"}:
        raise ValueError("invalid patch fields")
    _validate_path(patch["path"])
    validate_target(patch["module"], patch["qualname"])
    for key in ("before", "after"):
        candidate = patch[key]
        if not (isinstance(candidate, dict) and set(candidate) == {"commit", "digest"}
                and _hex(candidate["digest"]) and _hex(candidate["commit"], (40, 64))):
            raise ValueError(f"invalid {key} candidate")
    before, after = patch["before"], patch["after"]
    if len(before["commit"]) != len(after["commit"]):
        raise ValueError("candidate commit IDs must use the same Git object format")
    if before["commit"] == after["commit"] and before["digest"] != after["digest"]:
        raise ValueError("one commit cannot have two digests for the same target")
    _validate_runtime(patch["runtime"])


def _validate_runtime(runtime):
    if not (isinstance(runtime, dict) and set(runtime) == {"implementation", "version", "optimize"}
            and runtime["implementation"] == "cpython" and isinstance(runtime["version"], str)
            and re.fullmatch(r"3\.[0-9]+\.[0-9]+(?:(?:a|b|rc)[0-9]+)?\+?", runtime["version"])
            and type(runtime["optimize"]) is int and runtime["optimize"] in (0, 1, 2)):
        raise ValueError("invalid CPython runtime")


def _validate_expected(expected):
    if not isinstance(expected, list) or not expected or not all(map(valid_worker, expected)):
        raise ValueError("expected must be a nonempty list of printable worker IDs")
    if len(set(expected)) != len(expected):
        raise ValueError("expected worker IDs must be unique")


def _reference_time(max_age_seconds, now):
    """Read the clock once when checking age. Offline replay never needs it."""
    if max_age_seconds is not None and (type(max_age_seconds) is not int or max_age_seconds <= 0):
        raise ValueError("max_age_seconds must be a positive integer")
    if now is not None:
        try:
            if not isinstance(now, datetime) or now.utcoffset() is None:
                raise ValueError
            now = now.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("now must be a timezone-aware datetime in UTC range") from None
    if max_age_seconds is None:
        return None
    return now if now is not None else datetime.now(timezone.utc)


def _unobserved(worker, reason, **meta):
    return {"worker": worker, "status": "unobserved", "reason": reason, **meta}


def _classify(worker, samples, patch, owners, max_age_seconds, now):
    if not samples:
        return _unobserved(worker, "no_snapshot")
    if len(samples) > 1:
        return _unobserved(worker, "multiple_snapshots")
    sample = samples[0]
    if sample.get("schema") != "livediff.snapshot.v1":
        return _unobserved(worker, "invalid_snapshot")
    if any(sample.get(k) != patch[k] for k in ("module", "qualname")):
        return _unobserved(worker, "target_mismatch")

    # A failed collection need not invent a timestamp, instance or runtime.
    fields = set(sample)
    if fields == _ATTEMPT_FIELDS and sample["digest"] is None and sample["reason"] in _COLLECTION_FAILURES:
        return _unobserved(worker, sample["reason"])
    if fields != _CAPTURE_FIELDS:
        return _unobserved(worker, "invalid_snapshot")
    digest, reason = sample["digest"], sample["reason"]
    if digest is None:
        if not isinstance(reason, str) or not re.fullmatch("[a-z_]{1,64}", reason):
            return _unobserved(worker, "invalid_snapshot")
    elif not _hex(digest) or reason is not None:
        return _unobserved(worker, "invalid_snapshot")
    instance, pid = sample["instance"], sample["pid"]
    if not (_hex(instance, (32,)) and type(pid) is int and pid > 0):
        return _unobserved(worker, "invalid_snapshot")
    captured_at = sample["captured_at"]
    if not isinstance(captured_at, str) or not _TIMESTAMP.fullmatch(captured_at):
        return _unobserved(worker, "invalid_snapshot")
    try:
        captured = datetime.fromisoformat(captured_at).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return _unobserved(worker, "invalid_snapshot")
    meta = {"pid": pid, "instance": instance, "captured_at": captured_at}
    if len(owners[instance]) != 1:
        return _unobserved(worker, "reused_instance", **meta)
    if now is not None:
        # Integer arithmetic avoids rounding at the limit or overflow for large limits.
        age_us = (now - captured) // timedelta(microseconds=1)
        if age_us < 0:
            return _unobserved(worker, "future_snapshot", **meta)
        if age_us > max_age_seconds * 1_000_000:
            return _unobserved(worker, "stale_snapshot", **meta)
    if digest is None:
        return _unobserved(worker, reason, **meta)
    runtime = sample["runtime"]
    if runtime != patch["runtime"] or type(runtime["optimize"]) is not int:
        return _unobserved(worker, "runtime_mismatch", **meta)

    matches = [key for key in ("before", "after") if digest == patch[key]["digest"]]
    if len(matches) == 2:
        status, reason = "ambiguous", "same_candidate_code"
    elif not matches:
        status, reason = "other", "neither_candidate"
    else:
        status = matches[0]
    return {"worker": worker, "status": status, "reason": reason,
            "digest": digest, "matches": matches, **meta}


def _window(rows, max_age_seconds):
    # Include dated failures (such as stale snapshots) to explain rejected batches.
    times = [datetime.fromisoformat(row["captured_at"]).astimezone(timezone.utc)
             for row in rows if "captured_at" in row]
    return {
        "first": min(times).isoformat() if times else None,
        "last": max(times).isoformat() if times else None,
        "max_age_seconds": max_age_seconds,
    }


def compare(patch: dict, expected: list[str], snapshots: list[dict], *,
            max_age_seconds: int | None = None, now: datetime | None = None) -> dict:
    """Count each expected worker once. Supply an age limit to reject stale or future data."""
    _validate_patch(patch)
    _validate_expected(expected)
    now = _reference_time(max_age_seconds, now)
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
    rows = [_classify(worker, by_worker[worker], patch, owners, max_age_seconds, now)
            for worker in expected]
    counts = Counter(row["status"] for row in rows)
    summary = {
        "expected": len(expected),
        "observed": len(expected) - counts["unobserved"],
        "classified": counts["before"] + counts["after"],
        "counts": {s: counts[s] for s in ("before", "after", "ambiguous", "other", "unobserved")},
        "mixed": bool(counts["before"] and counts["after"]),
        "all_after": counts["after"] == len(expected) and not unexpected,
        "unexpected": unexpected,
        "checked_at": now.isoformat() if now else None,
        "window": _window(rows, max_age_seconds),
    }
    return {"schema": "livediff.report.v1", "patch": patch,
            "summary": summary, "workers": rows}
