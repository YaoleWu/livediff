"""Join comparable Git changes to a complete roster of worker generations."""

from collections import Counter, defaultdict

from .candidates import _validate_path
from .plan import _module
from .report import (
    _hex, _reference_time, _validate_expected, _validate_patch, _validate_runtime, _window, compare,
)
from .snapshot import valid_worker


def _binding(item):
    return item.get("module"), item.get("qualname")


def _validate_plan(plan):
    fields = {"schema", "before", "after", "runtime", "source_root", "targets", "review"}
    if (not isinstance(plan, dict) or set(plan) != fields
            or plan["schema"] != "livediff.plan.v1"):
        raise ValueError("expected a livediff.plan.v1 document")
    if not (_hex(plan["before"], (40, 64)) and _hex(plan["after"], (len(plan["before"]),))):
        raise ValueError("invalid plan revisions")
    _validate_runtime(plan["runtime"])
    if plan["source_root"] != ".":
        _validate_path(plan["source_root"])
    if not isinstance(plan["review"], list) or not isinstance(plan["targets"], list):
        raise ValueError("plan targets and review must be arrays")
    for entry in plan["review"]:
        if (not isinstance(entry, dict) or set(entry) - {"path", "reason", "qualname"}
                or not isinstance(entry.get("path"), str) or not entry["path"]
                or not isinstance(entry.get("reason"), str) or not entry["reason"].isidentifier()
                or ("qualname" in entry and not isinstance(entry["qualname"], str))):
            raise ValueError("invalid review entry")
    prefix = "" if plan["source_root"] == "." else plan["source_root"] + "/"
    keys = set()
    for patch in plan["targets"]:
        _validate_patch(patch)
        if (patch["runtime"] != plan["runtime"] or patch["before"]["commit"] != plan["before"]
                or patch["after"]["commit"] != plan["after"]):
            raise ValueError("plan targets must share the same revisions and runtime")
        path = patch["path"]
        if (not path.startswith(prefix) or not path.endswith(".py")
                or _module(path, prefix) != patch["module"]):
            raise ValueError("plan module does not match its source root and path")
        if _binding(patch) in keys:
            raise ValueError("duplicate binding in plan")
        keys.add(_binding(patch))
    return keys


def _group(samples, keys):
    if not isinstance(samples, list):
        raise ValueError("snapshots must be a flat array of snapshot records")
    groups = defaultdict(list)
    for sample in samples:
        if not isinstance(sample, dict) or not valid_worker(sample.get("worker")):
            raise ValueError("each snapshot needs a worker ID")
        key = _binding(sample)
        if not all(isinstance(part, str) for part in key) or key not in keys:
            raise ValueError("snapshot target is outside this plan")
        groups[key].append(sample)
    return groups


def _identity_conflicts(samples):
    """Check raw records before duplicates or unexpected IDs lose their metadata."""
    owners, identities = defaultdict(set), defaultdict(set)
    for sample in samples:
        instance, pid = sample.get("instance"), sample.get("pid")
        if _hex(instance, (32,)) and type(pid) is int and pid > 0:
            owners[instance].add(sample["worker"])
            identities[sample["worker"]].add((instance, pid))
    conflicts = {name: "generation_changed" for name, ids in identities.items() if len(ids) > 1}
    for workers in owners.values():
        if len(workers) > 1:
            conflicts.update(dict.fromkeys(workers, "reused_instance"))
    return conflicts


def _summarize(worker, cells, conflict):
    if conflict:
        # Downgrade matches, while retaining any more specific missing-data reason.
        for cell in cells:
            if cell["status"] != "unobserved":
                cell.pop("digest", None)
                cell.pop("matches", None)
                cell.update(status="unobserved", reason=conflict)
    counts = Counter(cell["status"] for cell in cells)
    observed = len(cells) - counts["unobserved"]
    if not observed:
        status = "unobserved"
    elif counts["after"] == len(cells):
        status = "after"
    elif counts["before"] == len(cells):
        status = "before"
    elif counts["before"] and counts["after"]:
        status = "mixed"
    else:
        status = "partial"
    return {
        "worker": worker, "status": status, "observed": observed,
        "classified": counts["before"] + counts["after"], "bindings": cells,
        "reason": conflict if cells else "no_comparable_targets",
    }


def compare_rollout(plan, expected, snapshots, *, max_age_seconds=None, now=None):
    """Compare one plan with flat observations. Never count an empty plan as a pass."""
    keys = _validate_plan(plan)
    _validate_expected(expected)
    now = _reference_time(max_age_seconds, now)
    groups = _group(snapshots, keys)
    rows = {worker: [] for worker in expected}
    for patch in plan["targets"]:
        report = compare(patch, expected, groups[_binding(patch)],
                         max_age_seconds=max_age_seconds, now=now)
        for result in report["workers"]:
            worker = result.pop("worker")
            rows[worker].append(dict(result, module=patch["module"], qualname=patch["qualname"]))

    conflicts = _identity_conflicts(snapshots)
    workers = [_summarize(name, cells, conflicts.get(name)) for name, cells in rows.items()]
    counts = Counter(worker["status"] for worker in workers)
    bindings = Counter(cell["status"] for worker in workers for cell in worker["bindings"])
    unexpected = sorted({sample["worker"] for sample in snapshots} - set(expected))
    unique_after = counts["after"] == len(expected) and not unexpected
    old = [w["worker"] for w in workers if any(c["status"] == "before" for c in w["bindings"])]
    unresolved = [w["worker"] for w in workers if not keys or w["classified"] < len(keys)]
    summary = {
        "expected": len(expected), "targets": len(keys), "checks": len(keys) * len(expected),
        "observed": sum(w["observed"] for w in workers),
        "classified": sum(w["classified"] for w in workers),
        "counts": {s: counts[s] for s in ("before", "after", "mixed", "partial", "unobserved")},
        "mixed": bool(bindings["before"] and bindings["after"]),
        "workers_with_before": old, "unresolved_workers": unresolved,
        "all_bindings_after": unique_after, "all_after": unique_after and not plan["review"],
        "unexpected": unexpected, "review_count": len(plan["review"]),
        "checked_at": now.isoformat() if now else None,
        "window": _window((cell for cells in rows.values() for cell in cells), max_age_seconds),
    }
    return {"schema": "livediff.rollout.v1", "plan": plan, "summary": summary, "workers": workers}
