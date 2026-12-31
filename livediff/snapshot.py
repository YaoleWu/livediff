"""Voluntary capture in this interpreter. No Git operations or external process lookup."""

import os
from datetime import datetime, timezone

from .bindings import observe, runtime


def valid_worker(value):
    return (type(value) is str and 0 < len(value) <= 256
            and value == value.strip() and value.isprintable())


# A PID is only local to a namespace. Keep a nonce across observations and
# change it after fork. Neither field authenticates a user-supplied worker ID.
if "_instances" not in globals():  # Retain this process identity on module reload.
    _instances: dict[int, str] = {}


def snapshot(worker: str, module: str, qualname: str) -> dict:
    """Capture one binding in this interpreter, without importing the target."""
    if not valid_worker(worker):
        raise ValueError("worker must be a printable instance ID of 1 to 256 characters")
    pid = os.getpid()
    return {
        "schema": "livediff.snapshot.v1",
        "worker": worker,
        "pid": pid,
        "instance": _instances.setdefault(pid, os.urandom(16).hex()),
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "runtime": runtime(),
        "module": module,
        "qualname": qualname,
        **observe(module, qualname),
    }


def snapshot_plan(worker: str, plan: dict) -> list[dict]:
    """Voluntarily sample each named binding. The caller controls the capture window."""
    if not valid_worker(worker):
        raise ValueError("worker must be a printable instance ID of 1 to 256 characters")
    if not isinstance(plan, dict) or plan.get("schema") != "livediff.plan.v1":
        raise ValueError("expected a livediff.plan.v1 document")
    targets = plan.get("targets")
    if not isinstance(targets, list) or not all(
        isinstance(patch, dict) and type(patch.get("module")) is str
        and type(patch.get("qualname")) is str for patch in targets
    ):
        raise ValueError("invalid plan targets")
    # Keep collection independent of the Git, AST and comparison modules.
    return [snapshot(worker, patch["module"], patch["qualname"]) for patch in targets]
