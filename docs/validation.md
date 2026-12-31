# Verification record

## LiveDiff 0.2.0 · local multi-target lab

2026-12-31 UTC · macOS on Apple Silicon · Git 2.50.1

The two-file lab kept five workers alive and compared two changed functions. The first worker had both old implementations. Worker-2 imported the billing rule before the overwrite and loaded the new policy later. Worker-3 loaded both new implementations. Worker-4 never imported either module. Worker-5 provided no samples. The three 2,048-token calls returned billable counts of 1,024, 1,024 and 0 respectively.

[The captured HTML report](rollout.png) shows six of ten bindings observed. Three matched before and three after. Four remained unobserved. The module-level threshold change stayed in review. The control function matched both candidates on all three observed workers.

Across CPython 3.11.15, 3.12.13, 3.13.15, 3.14.7 and 3.15.3, each interpreter passed the 47 focused tests and identified the same [SGLang target](sglang.md). The MCP stdio client checked the full plan, reproduced the CLI rollout report and rejected an expired batch. The standalone HTML exported by the demo was byte-identical to the replay. Offline browser checks at 320, 390 and 1,200 CSS pixels verified keyboard navigation, expanding details and page width.

This version's multi-target test used voluntary observations and a disabled-debugger negative control. The Linux results below cover the earlier single-target version only.

## LiveDiff 0.1.0 · previous single-target results

2026-12-31 UTC

## Linux CI · post-start collection

On [d88d621](https://github.com/YaoleWu/livediff/commit/d88d6218f98b08ca33be5484ece289ed1d05d0cf), both Ubuntu jobs ran `python -m livediff demo --remote`. Each started its own five children before the fixed collector was available. No worker was restarted. The command does not fall back to voluntary snapshots.

| Job | Old body | New body | Unresolved |
| --- | --- | --- | --- |
| [CPython 3.14.11](https://github.com/YaoleWu/livediff/actions/runs/52951463908/job/163941895007) | worker-1 | worker-2, worker-3 | worker-4, worker-5 |
| [CPython 3.15.3](https://github.com/YaoleWu/livediff/actions/runs/52951463908/job/163941894761) | worker-1 | worker-2, worker-3 | worker-4, worker-5 |

Worker 4 had never imported the target module. Worker 5 was deliberately excluded from collection and stayed on the roster. The three observed bindings produced True, False and False for the same input. The global-only control matched both revisions. These results apply to the lab's own child processes and runner permissions. They establish neither general attach access to existing services nor a latency bound.

## Local checks · macOS on Apple Silicon · Git 2.50.1

### Five real workers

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

In a separate isolated self-test, the same fixed collector scheduled through `sys.remote_exec` in the calling process returned the expected digests for both targets. That exercise checked callback execution only. **Cross-process collection without a preinstalled hook remains unverified on this host.** No privileges or OS settings were changed. The local checks did not access a live service or GPU. Linux CI is documented separately above.
