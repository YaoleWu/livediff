# LiveDiff

**Which Python workers still have the old code in memory?** LiveDiff compares function snapshots with two Git commits and names the workers you couldn't verify.

[中文说明](README.zh-CN.md) · [Real patch example](docs/sglang.md) · [Evidence and limits](docs/evidence.md) · [Codex skill](.agents/skills/livediff/SKILL.md)

Requires CPython 3.11+ and Git 2.28+. After cloning, the demo runs offline with no dependencies or API keys.

```sh
git clone https://github.com/YaoleWu/livediff.git
cd livediff
python3 -m livediff demo
```

![A real five-worker run. All three observed workers see the same disk hash. One still matches before, two match after, and two remain unknown.](docs/demo.svg)

**Scope of v0.1** · The demo uses five disposable processes and voluntary snapshots. For existing workers, bring snapshots from an approved in-process diagnostic path. The optional no-hook [CPython debugger lab](#can-i-check-without-a-restart) only targets its own children. LiveDiff has no arbitrary PID or script input.

## Why the same file gives different results

A worker imports a policy with a 1,024-token threshold. The demo overwrites the same file with a 4,096-token threshold, starts four more workers, then sends 2,048 tokens to three of them. All three read identical bytes from disk. The oldest still returns `True`. The new ones return `False`.

LiveDiff compiles both Git blobs without importing them. It compares the function currently bound in each worker with both candidates, including the nested function that holds the threshold. Worker 4 never imported the module. Worker 5 withholds its snapshot. **The denominator stays five.**

There's a second check. Move the threshold into a global and the answers still differ, but both function bodies match. LiveDiff reports `ambiguous` for all three. The response values are an independent control and never enter the classifier.

## Replay the evidence

Export to a fresh directory, let all workers exit, then rerun the comparison entirely offline.

```sh
python3 -m livediff demo --export run
python3 -m livediff check --patch run/patch.json \
  --expected run/expected.json --snapshots run/snapshots.json --json
```

Use `run/control-patch.json` and `run/control-snapshots.json` to replay the global-only change. Add `--require-after` to exit 1 unless every expected binding uniquely matches the after version and there are no extra IDs. Invalid input exits 2.

## Check your own patch

Find the changed functions in one Python file, without importing the module.

```sh
python3 -m livediff discover HEAD^ HEAD --repo ../service --path src/service/cache.py
```

Inspect the returned names and the skipped, added and removed definitions. A changed global or default argument can affect behavior even when the function body is unchanged. [Try it with a real SGLang fix](docs/sglang.md).

1. **Choose the landed change.** For each affected function, use the actual before and after revisions. Specify the repository root, source path, import name and direct qualified name. Run with the worker's CPython version and optimization level.

   ```sh
   python3 -m livediff prepare HEAD^ HEAD --repo ../service \
     --path src/service/cache.py --target service.cache:Cache.can_reuse > patch.json
   ```

2. **Bring a roster and samples.** Use immutable instance IDs from an independent inventory. Save all expected IDs as a JSON array in `expected.json`. From an already authorized diagnostics context **inside each worker**, capture a record for the same target.

   ```python
   from livediff import snapshot

   record = snapshot("pod-7/worker-2/start-84", "service.cache", "Cache.can_reuse")
   ```

   Collect the returned dictionaries as a JSON array in `snapshots.json`. Keep one sampling window and one record per instance. If a worker cannot respond, leave its ID on the roster. A fresh shell can only inspect itself.

3. **Compare.** This step needs only the three JSON files.

   ```sh
   python3 -m livediff check --patch patch.json --expected expected.json \
     --snapshots snapshots.json --require-after
   ```

| Result | Evidence for this binding |
| --- | --- |
| `before` / `after` | Matches exactly one of the two candidates |
| `ambiguous` | Both candidates compile to the same fingerprint |
| `other` | Observed a different implementation |
| `unobserved` | Missing or incompatible evidence, with a reason per worker |

The result covers the named binding at capture time. Retained aliases, live frames, default arguments, global values, native code and other functions can still differ. It cannot certify an entire commit or prove a request used the fix. [Read the contract](docs/evidence.md).

## Can I check without a restart?

If your running process already offers authorized Python diagnostics, you can use those to collect voluntary snapshots. Without that access, this release offers a **lab only** on CPython 3.14+.

```sh
python3 -m livediff demo --remote
```

This explicitly requests [CPython remote debugging](https://docs.python.org/3.14/library/sys.html#sys.remote_exec) on the demo's own newly created children. They start without a LiveDiff hook. A fixed collector runs in the target interpreter and has overhead. A submitted request is insufficient evidence. Permission denial stops further attempts, missing results stay unknown, and a failed lab exits 1 without switching modes.

**Verified on Linux with [CPython 3.14.11](https://github.com/YaoleWu/livediff/actions/runs/52951463908/job/163941895007) and [3.15.3](https://github.com/YaoleWu/livediff/actions/runs/52951463908/job/163941894761).** Both jobs found the old binding after the file changed, without restarting the workers or preloading a collector. On the tested Mac, the OS denied access and the lab reported zero observations. [See the evidence and limits](docs/validation.md)

## Ask an agent

> Which workers still run the pre-fix cache code? List the missing workers too.

Run the local Model Context Protocol server from this checkout, with a fixed repository root.

```sh
python3 -m livediff mcp --repo ../service
```

The stdio server exposes `discover_changes`, `prepare_patch` and `check_workers`. All three return JSON. It accepts snapshots inline and cannot attach to any worker. The [repo-local Codex skill](.agents/skills/livediff/SKILL.md) also works with just the CLI. [Client setup and inputs](docs/evidence.md#agents)

## Develop

```sh
python3 -m unittest discover -s tests -v
```

Install from a trusted checkout with `python3 -m pip install .` in a virtual environment for the `livediff` console command. Building uses setuptools. Running uses the standard library and local Git for candidate preparation.

[Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)
