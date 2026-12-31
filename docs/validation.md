# Local verification record

2026-12-31 UTC · macOS on Apple Silicon · Git 2.50.1 · LiveDiff 0.1.0

## Five real workers

The offline lab created two local Git commits, imported the first policy into a child process, overwrote the file in place, started four additional processes and collected observations before terminating them. All five were alive during the check. The three requests were issued after the overwrite.

| Worker | File digest prefix | Function digest prefix | 2,048 tokens | Verdict |
| --- | --- | --- | --- | --- |
| worker-1 | `fa0be8fb0764` | `8cb7cf28f9fa` | True | before |
| worker-2 | `fa0be8fb0764` | `1a8d770751f2` | False | after |
| worker-3 | `fa0be8fb0764` | `1a8d770751f2` | False | after |
| worker-4 | — | — | — | module_not_loaded |
| worker-5 | — | — | — | no_snapshot |

These prefixes and the [README figure](demo.svg) come from CPython 3.15.3 at optimization level 0. The global-only control produced the same three answers but **zero uniquely classified workers**. The two candidates were indistinguishable in all three observed bindings. No model, production process or customer data was used.

## Reproduce

```sh
python3 -m livediff demo --export evidence
python3 -m livediff check --patch evidence/patch.json \
  --expected evidence/expected.json --snapshots evidence/snapshots.json
python3 -m livediff check --patch evidence/control-patch.json \
  --expected evidence/expected.json --snapshots evidence/control-snapshots.json
python3 -m unittest discover -s tests -v
```

The focused suite passed on CPython 3.11.15, 3.12.13, 3.13.15, 3.14.7 and 3.15.3. Each interpreter ran real worker and Git fixtures. Tests also cover nested code, constant types, hash-seed independence, exception tables, missing modules, duplicate IDs, reused observers, incompatible runtimes, invalid inputs, disabled debugging and MCP errors. Offline replay matched the original reports and `--require-after` rejected the mixed and ambiguous runs.

A separate stdio client initialized the local MCP server, listed the available tools, prepared the [SGLang source fixture](sglang.md) and compared the demo snapshots. Both structured responses matched the corresponding CLI JSON.

We also installed the wheel in a clean virtual environment, invoked the console command outside the checkout and reproduced the exported report. The extracted source archive ran independently with its relative documentation, figure and skill links intact. A separate CPython 3.14.7 run with optimization level 2 reproduced the mixed result.

## Remote debugging is a separate experiment

The optional command `python3 -m livediff demo --remote` only addresses its own children. On CPython 3.15.3 the OS rejected the first parent-to-child request. LiveDiff recorded one `permission_denied`, three `skipped_after_denial` results and one `no_snapshot`. It returned 1 with zero observed bindings, even though the fixture had returned three application responses.

On CPython 3.13.15 the same command reported `unsupported_interpreter` and also returned 1 with zero observations.

In a separate isolated self-test, the same fixed collector scheduled through `sys.remote_exec` in the calling process returned the expected digests for both targets. That exercise checked callback execution only. **Cross-process collection without a preinstalled hook remains unverified on this host.** No privileges or OS settings were changed. No live service, GPU, Linux host or remote CI runner was tested.
