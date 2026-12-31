"""An isolated lab. All processes, sources and diagnostic code are fixed here."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

from .candidates import prepare
from .plan import plan
from .report import compare
from .rollout import compare_rollout

_MODULE = "demo_policy"
_TARGETS = ((_MODULE, "can_reuse"), (_MODULE, "via_global"), ("demo_budget", "billable"))
_BUDGET = "def billable(tokens):\n    return max(0, tokens - {limit})\n"
_ROSTER = ["worker-1", "worker-2", "worker-3", "worker-4", "worker-5"]
_POLICY = """\
LIMIT = {limit}

def can_reuse(tokens):
    def enough(n):
        return n >= {limit}
    return enough(tokens)

def via_global(tokens):
    return tokens >= LIMIT
"""

# The remote lab runs just this application. There is no LiveDiff import,
# command listener or preloaded probe. It also exits if the parent goes away.
_APP = """\
import hashlib
import json
import os
from pathlib import Path
import sys
import time

worker = sys.argv[1]
if worker != "worker-4":
    import demo_budget as budget
if worker not in ("worker-2", "worker-4"):
    import demo_policy as policy

def publish(name, payload):
    temp = Path(name + ".tmp")
    temp.write_text(json.dumps(payload), encoding="utf-8")
    temp.replace(name)

deadline = time.monotonic() + 60
Path(worker + ".ready").touch()
while not Path("request").exists():
    if time.monotonic() > deadline:
        sys.exit(1)
    time.sleep(0.01)

if worker == "worker-2":
    # This process imported the budget eagerly and the policy lazily.
    import demo_policy as policy
if worker in ("worker-1", "worker-2", "worker-3"):
    publish(worker + ".response", {
        "pid": os.getpid(),
        "file_sha256": hashlib.sha256(Path(policy.__file__).read_bytes()).hexdigest(),
        "can_reuse": policy.can_reuse(2048),
        "via_global": policy.via_global(2048),
        "billable": budget.billable(2048),
    })
"""
_WAIT = """
while not Path("stop").exists() and time.monotonic() < deadline:
    time.sleep(0.01)
"""
# The same fixed collector runs either voluntarily or via CPython, never both.
_COLLECTOR = """\
def _collect_livediff_lab():
    import json
    import os
    import sys
    from pathlib import Path
    from livediff import snapshot
    worker = sys.argv[1]
    records = [snapshot(worker, module, target) for module, target in _LAB_BINDINGS]
    destination = Path(str(os.getpid()) + ".json")
    temp = destination.with_suffix(".part")
    temp.write_text(json.dumps(records), encoding="utf-8")
    temp.replace(destination)

_collect_livediff_lab()
""".replace("_LAB_BINDINGS", repr(_TARGETS))


def _commit(root, limit):
    # Keep local identity, signing, filters and hooks out of the temporary repo.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_AUTHOR_NAME="LiveDiff fixture", GIT_COMMITTER_NAME="LiveDiff fixture",
               GIT_AUTHOR_EMAIL="fixture@example.invalid", GIT_COMMITTER_EMAIL="fixture@example.invalid")

    def git(*args):
        subprocess.run(["git", *args], cwd=root, env=env, check=True, timeout=10,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)

    if not (root / ".git").exists():
        git("init", "--quiet", "--template=", "-b", "main")
    (root / "demo_policy.py").write_text(_POLICY.format(limit=limit), encoding="utf-8")
    (root / "demo_budget.py").write_text(_BUDGET.format(limit=limit), encoding="utf-8")
    git("add", "demo_policy.py", "demo_budget.py")
    git("commit", "--quiet", "-m", f"Use {limit} tokens")


def _wait(path, child, timeout=5):
    end = time.monotonic() + timeout
    while not path.is_file():
        if child.poll() is not None:
            raise ChildProcessError("demo worker exited before responding")
        if time.monotonic() >= end:
            raise TimeoutError("demo worker did not respond")
        time.sleep(0.01)


def _stop(child):
    try:
        child.wait(timeout=2)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


def _disabled():
    return bool(os.environ.get("PYTHON_DISABLE_REMOTE_DEBUG")) or "disable-remote-debug" in sys._xoptions


def _launch(root, stack, worker):
    flags = ["-B", "-E", "-s", "-S"]
    if _disabled() and sys.version_info >= (3, 14):
        flags.extend(("-X", "disable-remote-debug"))
    if sys.flags.optimize:
        flags.append("-" + "O" * sys.flags.optimize)
    child = subprocess.Popen(
        [sys.executable, *flags, "worker.py", worker], cwd=root,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
    )
    stack.callback(_stop, child)
    _wait(root / f"{worker}.ready", child)
    return child


def _request_probe(root, child):
    """One request on an owned, unreaped child. Submission alone proves nothing."""
    if _disabled():
        return "debugger_unavailable"
    if not hasattr(sys, "remote_exec"):
        return "unsupported_interpreter"
    if child.poll() is not None:
        return "worker_exited"
    try:
        sys.remote_exec(child.pid, str(root / "lab_probe.py"))
        _wait(root / f"{child.pid}.json", child, timeout=3)
    except PermissionError:
        return "permission_denied"
    except (ChildProcessError, ProcessLookupError):
        return "worker_exited"
    except TimeoutError:
        return "timeout"
    except (OSError, RuntimeError, ValueError):
        return "debugger_unavailable"
    return None


def _collect(root, children, remote):
    batches = [[] for _ in _TARGETS]
    denied = False
    # Worker 5 is real, but deliberately outside collection. It stays on the roster.
    for worker, child in zip(_ROSTER[:-1], children):
        path = root / f"{child.pid}.json"
        if remote:
            failure = "skipped_after_denial" if denied else _request_probe(root, child)
            denied |= failure == "permission_denied"
            if failure:
                for batch, (module, target) in zip(batches, _TARGETS):
                    batch.append({"schema": "livediff.snapshot.v1", "worker": worker,
                                  "module": module, "qualname": target,
                                  "digest": None, "reason": failure})
                continue
        else:
            _wait(path, child)
        records = json.loads(path.read_text(encoding="utf-8"))
        for batch, record in zip(batches, records, strict=True):
            if record["worker"] != worker or record["pid"] != child.pid:
                raise ValueError("unexpected lab worker identity")
            batch.append(record)
    return batches


def _experiment(root, remote):
    root = root.resolve()
    app = _APP if remote else _APP + '\nif worker != "worker-5":\n    import lab_probe\n'
    (root / "worker.py").write_text(app + _WAIT, encoding="utf-8")
    _commit(root, 1024)
    with ExitStack() as stack:
        children = []
        try:
            for worker in _ROSTER[:2]:
                children.append(_launch(root, stack, worker))
            # Replace both files while two workers are still alive.
            _commit(root, 4096)
            for worker in _ROSTER[2:]:
                children.append(_launch(root, stack, worker))
            changes = plan(str(root), "HEAD^", "HEAD")
            patches = [prepare(str(root), "HEAD^", "HEAD", "demo_policy.py", module, target)
                       for module, target in _TARGETS[:2]]

            # Only make the fixed observer available after all five workers start.
            (root / "livediff").mkdir()
            for name in ("__init__.py", "snapshot.py", "bindings.py"):
                shutil.copyfile(Path(__file__).with_name(name), root / "livediff" / name)
            (root / "lab_probe.py").write_text(_COLLECTOR, encoding="utf-8")
            (root / "request").touch()
            responses = {}
            disk = hashlib.sha256((root / "demo_policy.py").read_bytes()).hexdigest()
            for worker, child in zip(_ROSTER[:3], children):
                path = root / f"{worker}.response"
                _wait(path, child)
                record = json.loads(path.read_text(encoding="utf-8"))
                expected = worker == _ROSTER[0]
                if (record["pid"] != child.pid or record["file_sha256"] != disk
                        or record["can_reuse"] is not expected or record["via_global"] is not expected
                        or record["billable"] != (1024 if worker in _ROSTER[:2] else 0)):
                    raise ValueError("fixture did not reproduce same-file behavior drift")
                responses[worker] = record
            batches = _collect(root, children, remote)
            if any(child.poll() is not None for child in children):
                raise ValueError("a lab process exited during collection")
        finally:
            (root / "stop").touch()
    return patches, batches, responses, changes


def _verify_reports(report, control, rollout):
    """A mixed row alone cannot prove which binding is old or why evidence is missing."""
    before, after = ("before", None), ("after", None)
    ambiguous = ("ambiguous", "same_candidate_code")
    unloaded = ("unobserved", "module_not_loaded")
    absent = ("unobserved", "no_snapshot")
    # Overall verdict, billing rule, cache policy, global-only control.
    expected = [
        ("before", before, before, ambiguous),
        ("mixed", before, after, ambiguous),
        ("after", after, after, ambiguous),
        ("unobserved", unloaded, unloaded, unloaded),
        ("unobserved", absent, absent, absent),
    ]

    def outcome(record):
        return record["status"], record["reason"]

    for result in (report, control, rollout):
        if [row["worker"] for row in result["workers"]] != _ROSTER:
            return False
    for i, (status, budget, policy, global_only) in enumerate(expected):
        row = rollout["workers"][i]
        if row["status"] != status or len(row["bindings"]) != 2:
            return False
        actual = {(cell["module"], cell["qualname"]): outcome(cell) for cell in row["bindings"]}
        if actual != {("demo_budget", "billable"): budget, (_MODULE, "can_reuse"): policy}:
            return False
        if outcome(report["workers"][i]) != policy or outcome(control["workers"][i]) != global_only:
            return False
    return rollout["plan"]["review"] == [{"path": "demo_policy.py", "reason": "module_scope_changed"}]


def demo(remote=False, export=None):
    """Run and verify the lab. A blocked debugger stays visibly unverified."""
    if export is not None and Path(export).exists():
        raise ValueError("export must name a new directory")
    with tempfile.TemporaryDirectory(prefix="livediff-") as temp:
        patches, batches, responses, changes = _experiment(Path(temp), remote)
    rollout_samples = batches[0] + batches[2]
    rollout = compare_rollout(changes, _ROSTER, rollout_samples)
    report, control = [compare(p, _ROSTER, s) for p, s in zip(patches, batches)]
    verified = _verify_reports(report, control, rollout)
    if not verified and not remote:
        raise ValueError("voluntary lab verdict did not match the observed behavior")
    result = {
        "schema": "livediff.demo.v1", "mode": "remote" if remote else "voluntary",
        "verified": verified, "input_tokens": 2048, "responses": responses,
        "report": report, "global_control": control, "rollout": rollout,
    }
    if export is not None:
        from .html_report import render_html

        directory = Path(export)
        directory.mkdir(mode=0o700)
        for name, data in (("expected", _ROSTER), ("patch", patches[0]),
                           ("snapshots", batches[0]), ("control-patch", patches[1]),
                           ("control-snapshots", batches[1]), ("demo", result),
                           ("plan", changes), ("rollout-snapshots", rollout_samples)):
            (directory / f"{name}.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        (directory / "rollout.html").write_text(render_html(rollout) + "\n", encoding="utf-8")
    return result
