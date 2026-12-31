# Evidence contract

## From a change to a worker matrix

`plan BEFORE AFTER --repo REPO --source-root src` compares the two committed trees. Use the directory on the Python import path. For example, `src/cache/__init__.py` maps to `cache`. The default root is `.`. Verify this mapping before collection, especially for monorepos, import aliases and generated packages. The tool does not infer deployment layouts.

Each modified, mappable Python file is compiled once per side. A digest change adds a target. Syntax changes outside supported bodies appear in `review`, including module or class state, function headers and definitions that cannot be isolated. New and deleted files, files outside the import root, non-Python edits and unreadable blobs remain visible. Renames appear as removal plus addition. A change to comments alone normally yields no targets.

Use the decoded plan in an approved in-process context with `livediff.snapshot_plan(worker_id, plan)`. The returned list has one record per target. Concatenate these lists without nesting, and preserve all IDs on a separate roster. Collection is sequential and cannot guarantee an atomic view. A plan and samples must come from trusted sources. They carry no proof of authenticity.

`check --plan` produces a `livediff.rollout.v1` report. Its rows contain individual binding verdicts and a worker summary.

| Worker status | Meaning |
| --- | --- |
| `before` or `after` | Every target uniquely matched that side |
| `mixed` | At least one unique match on each side, possibly with other gaps |
| `partial` | Some evidence, but neither a complete verdict nor proof of mixing |
| `unobserved` | No comparable binding, inconsistent generation, or no targets |

`expected` counts workers. `checks` is workers × targets. `observed` counts comparable bindings and `classified` counts unique matches. `workers_with_before` includes any worker with an old match. `unresolved_workers` includes any worker missing a unique verdict on at least one target. These lists can overlap. A changed PID or instance marker across targets causes `generation_changed`. An observer claimed by multiple workers causes `reused_instance`. Both suppress positive matches while preserving missing-cell reasons.

`all_bindings_after` requires at least one target, only after matches and an exact roster. `all_after` additionally requires an empty review list. Even a new test or documentation file blocks this conservative gate. Inspect the diff and state the remaining scope separately. An out-of-plan snapshot fails input validation. `--html` writes standalone HTML to stdout for plan checks. It includes identifiers, timestamps and fingerprints, so share it only within the authorized audience.

### Freshness

Both check modes accept `--max-age-seconds N` for a positive integer N. A single UTC reference time is used for all cells. A sample exactly N seconds old is accepted. Older or future records become `stale_snapshot` or `future_snapshot`. `summary.checked_at` records the reference when enabled. The capture window includes dated failures to help diagnose clock skew. With no age limit, replay never consults the clock. A fresh timestamp alone cannot prove the worker still exists.

### One binding

```sh
python3 -m livediff discover HEAD^ HEAD --repo ../service --path src/service/cache.py
python3 -m livediff prepare HEAD^ HEAD --repo ../service \
  --path src/service/cache.py --target service.cache:Cache.can_reuse > patch.json
python3 -m livediff check --patch patch.json --expected expected.json --snapshots snapshots.json
```

Collect one record per worker with `livediff.snapshot(worker_id, "service.cache", "Cache.can_reuse")`. For the demo's global-only control use `control-patch.json` and `control-snapshots.json` with the same roster.

## What a match means

Each comparison has one module and one qualified name. In the target interpreter, LiveDiff reads the named binding from an already loaded module or an ordinary class dictionary. For static and class methods, it reads the underlying Python function. It does not import the target, call the function, follow `__wrapped__` or resolve application descriptors. A binding can change again immediately after capture.

The Git side resolves both refs to commit IDs, reads the committed blobs and compiles them with `dont_inherit=True` at the current optimization level. It walks the syntax tree and child code objects without executing either module. Supply trusted local inputs. Python compilation consumes resources and is not a sandbox. Missing local objects fail preparation.

A v1 digest covers the [code object](https://docs.python.org/3/reference/datamodel.html#code-objects) name and qualified name, argument counts, stack size, local count, flags, bytecode, names, local and closure variable layouts, exception table, typed constants and recursively nested code. The representation orders frozensets and preserves float bit patterns. SHA-256 runs over the canonical ASCII representation. Paths, first-line metadata and position tables are excluded. Function-local classes are rejected because some compilers embed line numbers in their class bodies.

Use the same LiveDiff release, CPython patch version and optimization level for collection and preparation. Runtime metadata is checked before comparing digests. The offline reader itself can run on another supported version. Instrumentation, custom loaders or builds may still produce other bytecode.

### Limits

- Both revisions must contain the same direct named definition at the same relative path. Conditional or repeated definitions, arbitrary decorators, locally defined classes and compiler-elided functions can prevent preparation. New, removed or renamed functions need manual review.
- The observer supports regular functions, async functions and direct ordinary methods, including `staticmethod` and `classmethod`. Inherited methods, custom metaclasses, proxies and native callables are outside this scope.
- Defaults, closure contents, globals, class state, decorators, dependencies, native kernels and model weights can alter behavior independently. If both code objects match the observed one, the result is `ambiguous`. If neither does, the result is `other`.
- A unique match proves agreement on these fields. Other commits can have the same implementation. Retained references, other interpreters in the same process, in-flight calls and request routing require separate evidence. Check all relevant targets before discussing a multi-function fix.

## Inputs

Run `python3 -m livediff demo --export run` for real examples of each document. Preserve JSON values in transit.

| File | Content |
| --- | --- |
| `plan.json` | `livediff.plan.v1` with both commits, runtime, source root, comparable targets and review items. |
| `rollout-snapshots.json` | Flat array of worker × target observations. |
| `rollout.html` | Self-contained rendering of the plan check. |
| `patch.json` | `livediff.patch.v1` from `prepare`. Contains path, module, qualname, runtime and full before/after commit IDs and digests. |
| `expected.json` | Nonempty array of unique, printable worker instance IDs, 1–256 characters each. Include the worker's generation. |
| `snapshots.json` | Array of `livediff.snapshot.v1` records, one target per file. Empty arrays are valid. |
| `control-*.json` | Separate patch and observations for the global-only control. |
| `demo.json` | `livediff.demo.v1` with the multi-target rollout, single-target and control reports and three independent application responses. |

A voluntary record includes `worker`, `pid`, `instance`, UTC `captured_at`, `runtime`, `module`, `qualname`, `digest` and `reason`. The instance is a random marker for the observer in this interpreter, keyed by PID and retained across ordinary reloads. The lab can also report failed attempts with a null digest and no invented process metadata.

**Identity and time are caller responsibilities.** Snapshots are self-reported. This tool cannot authenticate the producer, discover missing machines, detect an old batch reused as current, or establish a process start time. Use a trusted collection path, verify the roster independently, and reject stale windows. PIDs can repeat across containers. Do not use a PID alone as the roster ID. Keep operational metadata private.

## Reading a report

The `livediff.report.v1` document contains `patch`, `summary` and one row per expected worker in roster order.

- `expected` counts every slot. `observed` counts comparable digests, including `other` and `ambiguous`. `classified` counts only unique before/after matches.
- `counts` partitions the roster. `mixed` requires at least one unique match on each side. `all_after` requires every slot to match only after and no unexpected IDs.
- Extra worker IDs appear under `unexpected` and cannot inflate coverage. Duplicate samples for one ID produce `multiple_snapshots`. Reusing one observer instance across IDs produces `reused_instance`.
- Missing or unusable evidence is `unobserved`. Reasons distinguish `no_snapshot`, `module_not_loaded`, `binding_not_found`, `unsupported_binding`, `wrapped_function`, `runtime_mismatch`, `target_mismatch`, `invalid_snapshot` and collection failures. A denied operation never counts as a match.

The CLI prints text by default for `check` and `demo`. Use `--json` to preserve all fields. `prepare` always prints JSON. A successful comparison exits 0 even on a mixed result unless `--require-after` is given. The demo's exit code tests reproduction of the fixture, so a verified mixed demo exits 0.

## Collection modes

| Mode | Prerequisite | What executes |
| --- | --- | --- |
| Offline comparison | Patch, roster and existing snapshots | Local JSON processing only |
| Voluntary collection | Approved code path inside a worker with LiveDiff available | Standard-library observer in the current interpreter |
| Remote lab | Matching CPython 3.14+ with debugging permitted, shared readable lab directory | A fixed observer scheduled in the lab child's main interpreter |

The lab's remote app starts before the observer files exist. [CPython's debug API](https://docs.python.org/3.14/library/sys.html#sys.remote_exec) schedules work asynchronously. The parent waits for a complete response, checks the PID and worker ID, and compares the digests. A timeout gives no evidence about what was loaded. The parent waits for child exit before removing the directory. Disabled debugging and [OS restrictions](https://docs.python.org/3.14/howto/remote_debugging.html) are respected. A permission denial stops the remaining attempts. There is no external PID, script selection, privilege escalation or fallback mode.

## Agents

Launch the stdio server from the LiveDiff checkout with `python3 -m livediff mcp --repo ../service`. If the package is installed in a dedicated environment, configure the client to run the installed command with a repository the operator selected. For example, for a client started from the service repository with that environment on its PATH, use the following project configuration.

```toml
[mcp_servers.livediff]
command = "livediff"
args = ["mcp", "--repo", "."]
```

The client must use the intended working directory. Choose the repository at launch. Callers cannot change it through tool arguments.

| MCP tool | Required arguments | Structured result |
| --- | --- | --- |
| `plan_rollout` | `before`, `after`, optional `source_root` | Plan with targets and review items |
| `check_rollout` | `plan`, `expected`, flat `snapshots`, optional `max_age_seconds` | Worker × target report |
| `discover_changes` | `before`, `after`, `path` as strings | Changed function bodies, added and removed names, skipped definitions |
| `prepare_patch` | `before`, `after`, `path`, `module`, `qualname` as strings | Patch object |
| `check_workers` | `patch` object, `expected` ID array, `snapshots` record array, optional `max_age_seconds` | Report object |

The server uses newline-delimited JSON-RPC over stdio. It supports [2025 initialization](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) for 2025-06-18 and 2025-11-25, and [2026 request metadata](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning) for 2026-07-28. Tools run serially. They return structured JSON and matching text for clients that need it. No HTTP listener, background collection or process control is exposed.

To reuse the [Codex skill](../.agents/skills/livediff/SKILL.md) in a different checkout, copy its `livediff` directory under that repository's `.agents/skills/` with the owner's approval. Ensure the CLI is installed or use the configured server. The skill also works from this repository without changing global configuration.
