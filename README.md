# LiveDiff

**Which Python workers still have the old code in memory?** Give LiveDiff two Git revisions, a worker roster and runtime snapshots. It finds the changed functions and shows which workers still bind old code, including workers that loaded only half the fix.

[中文说明](README.zh-CN.md) · [Real SGLang patch](docs/sglang.md) · [Evidence and limits](docs/evidence.md) · [Codex skill](.agents/skills/livediff/SKILL.md)

From this checkout, try the offline lab with CPython 3.11+ and Git 2.28+. No install, API key or account.

```sh
python3 -m livediff demo --export run
```

Open **`run/rollout.html`** and expand worker-2. It uses the new cache policy but still bills 1,024 tokens under the old rule. Use a fresh directory for each export or omit `--export run` for terminal output only.

![Five real workers. One is old, one mixes old and new functions, one matches both new functions and two remain unobserved.](docs/rollout.png)

**Access boundary** · The default lab uses voluntary snapshots from disposable processes. For existing workers, bring snapshots from an approved in-process diagnostic path. The optional [no-hook lab](#can-i-check-without-a-restart) only targets its own children. LiveDiff accepts no external PID or diagnostic script.

## What happened to worker-2?

Two workers start, then two Python files are overwritten in place. Three more workers start. After the update, the first three process the same 2,048-token input. They all see **the same cache policy file on disk**.

| Worker | Cache policy | Billing rule | Reuse? | Billable tokens |
| --- | --- | --- | --- | ---: |
| worker-1 | Before | Before | True | 1,024 |
| worker-2 | After | Before | False | 1,024 |
| worker-3 | After | After | False | 0 |

Worker-2 imported billing early and the cache policy lazily. Checking only the policy would miss its old billing rule. Worker-4 never imports either module. Worker-5 withholds its snapshots. The denominator remains five workers × two bindings.

LiveDiff compiles both Git versions without importing them. It fingerprints the functions currently bound in each worker, including typed constants and nested code. Application responses independently verify the demo. They never enter the classifier.

A control function reads the threshold from a global variable. The same three workers return different answers, yet their function bodies match both candidates. The single-function check says `ambiguous`. The full plan flags the module-level change for review.

## Replay without any running processes

```sh
python3 -m livediff check --plan run/plan.json --expected run/expected.json \
  --snapshots run/rollout-snapshots.json --json
```

The fastest fields to inspect are `summary.workers_with_before` and `summary.unresolved_workers`. The lists can overlap. Replace `--json` with `--html` to emit the self-contained report, or omit it for text.

## Check your own PR

**1. Compile the landed change.** Use the actual two local revisions and the workers' CPython version and optimization level. Set the import root explicitly. For example, `--source-root src` maps `src/service/cache.py` to `service.cache`.

```sh
python3 -m livediff plan HEAD^ HEAD --repo ../service --source-root src > plan.json
```

Check the inferred module names against the service. The plan retains unsupported changes under `review`, including additions, deletions, globals and files outside the import root. [See a real SGLang example](docs/sglang.md).

**2. Bring a roster and snapshots.** Save independently known, generation-specific worker IDs as a JSON array in `expected.json`. In each worker's approved diagnostic context, supply the trusted plan as a decoded dictionary.

```python
from livediff import snapshot_plan

records = snapshot_plan("pod-7/worker-2/start-84", plan)
```

Concatenate the returned lists into one flat JSON array in `samples.json`. Keep missing workers on the roster. Running this in a new shell can only inspect that shell's interpreter. Collection reads current bindings in sequence and does not import the target modules.

**3. Compare.** For a current rollout, choose a suitable freshness window. This example rejects timestamps older than 60 seconds or in the future.

```sh
python3 -m livediff check --plan plan.json --expected expected.json \
  --snapshots samples.json --max-age-seconds 60 --require-after
```

`--require-after` exits 1 unless every planned binding on every expected worker uniquely matches after, there are no extra workers and no review items remain. Empty plans cannot pass. Invalid input exits 2. Omit the age limit to replay historical evidence.

Even a full match is scoped to these bindings at capture time. Global state, dependencies, old aliases, native code and in-flight calls can differ. A match cannot establish that a request used the fix. [Evidence contract and single-function commands](docs/evidence.md)

## Can I check without a restart?

An existing authorized diagnostics channel can collect voluntary snapshots from running workers. Without a preinstalled hook, this release provides a **lab only** on CPython 3.14+.

```sh
python3 -m livediff demo --remote
```

This explicitly requests [CPython remote debugging](https://docs.python.org/3.14/library/sys.html#sys.remote_exec) on newly created lab children. They start before any observer files exist. A fixed collector runs inside the child interpreter and has overhead. Denial stops further attempts. An unverified experiment exits 1 with no fallback.

The earlier single-target lab passed on Linux with [CPython 3.14](https://github.com/YaoleWu/livediff/actions/runs/52951463908/job/163941895007) and [3.15](https://github.com/YaoleWu/livediff/actions/runs/52951463908/job/163941894761). The tested Mac denied cross-process access. [Version-specific results](docs/validation.md)

## Ask an agent

> Which workers still use any pre-fix function? Which workers couldn't you verify?

```sh
python3 -m livediff mcp --repo ../service
```

The local stdio server exposes `plan_rollout` and `check_rollout` for a complete change, plus `discover_changes`, `prepare_patch` and `check_workers` for narrower checks. It accepts snapshots inline and has no process control. The [Codex skill](.agents/skills/livediff/SKILL.md) also works with the CLI alone. [Client setup](docs/evidence.md#agents)

## Develop

```sh
python3 -m unittest discover -s tests -v
```

Install from a trusted checkout with `python3 -m pip install .` in a virtual environment for the `livediff` console command. Building uses setuptools. Runtime code uses the standard library and local Git for candidate preparation.

[Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)
