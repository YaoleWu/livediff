# Can a real patch be identified?

[SGLang PR #38349](https://github.com/sgl-project/sglang/pull/38349) changed how `PureSWARadixCache.cache_finished_req` releases the tail of a request that finishes without cache insertion. The [landed commit](https://github.com/sgl-project/sglang/commit/19b83b4b9d47a485dbd1077fbe89c7da0141eabd) and its parent compile to different method bodies on all five CPython versions checked.

## Reproduce with local history

Use a trusted SGLang checkout that already contains both commits and their blobs. Run this from LiveDiff. It reads the committed file at both revisions, leaves the worktree unchanged and does not import SGLang or load a model.

For the whole patch, compare both trees and map the Python import root.

```sh
python3 -m livediff plan \
  cc7e43ad2229f264988125dcc6f6ec409c9013d6 \
  19b83b4b9d47a485dbd1077fbe89c7da0141eabd \
  --repo ../sglang --source-root python
```

The 0.2.0 check used a local two-commit fixture containing both changed files, including the [new test](https://github.com/sgl-project/sglang/blob/19b83b4b9d47a485dbd1077fbe89c7da0141eabd/test/registered/unit/mem_cache/test_pure_swa_radix_cache.py) with blob ID `b9f108dd170ea8ae5fd03f2851afb1c3d09c810f`. All five interpreters found one target, `PureSWARadixCache.cache_finished_req`, and one `file_added` item for the test. This keeps a known body match separate from coverage of the rest of the change.

For a single file, use discovery instead.

```sh
python3 -m livediff discover \
  cc7e43ad2229f264988125dcc6f6ec409c9013d6 \
  19b83b4b9d47a485dbd1077fbe89c7da0141eabd \
  --repo ../sglang \
  --path python/sglang/srt/mem_cache/pure_swa_radix_cache.py
```

Expect `PureSWARadixCache.cache_finished_req` in `changed`, 10 equal bodies and no skipped definitions. Prepare the two fingerprints for that method.

```sh
python3 -m livediff prepare \
  cc7e43ad2229f264988125dcc6f6ec409c9013d6 \
  19b83b4b9d47a485dbd1077fbe89c7da0141eabd \
  --repo ../sglang \
  --path python/sglang/srt/mem_cache/pure_swa_radix_cache.py \
  --target sglang.srt.mem_cache.pure_swa_radix_cache:PureSWARadixCache.cache_finished_req
```

Use the actual import name in the workers you want to check. Select a fresh roster and one snapshot per worker for that exact target. A different container or missing module does not establish which code a worker has bound.

## What was measured

On 2026-12-31, we verified the parent relationship, retrieved the two public Python files and checked each blob with `git hash-object`. We committed those byte-identical files to a disposable two-revision Git fixture. The fixture commit IDs are local. The command above instead uses the upstream history.

| Source | Git blob ID |
| --- | --- |
| [Parent](https://github.com/sgl-project/sglang/blob/cc7e43ad2229f264988125dcc6f6ec409c9013d6/python/sglang/srt/mem_cache/pure_swa_radix_cache.py) | `6dbed5b865e6dcba12125dcbc272ff81a2f1b172` |
| [Landed](https://github.com/sgl-project/sglang/blob/19b83b4b9d47a485dbd1077fbe89c7da0141eabd/python/sglang/srt/mem_cache/pure_swa_radix_cache.py) | `0636d0c1359080b8799b09a7783d90250d762927` |

We compared all 11 direct methods of this class in each interpreter with optimization level 0. Only `cache_finished_req` changed fingerprint. These are 12-character prefixes for display. LiveDiff compares the full digests.

| CPython | Before | After |
| --- | --- | --- |
| 3.11.15 | `9f6562731323` | `9d1d32f63d66` |
| 3.12.13 | `407211c31ab5` | `eb2ea0481ad2` |
| 3.13.15 | `1f35ef951f7f` | `ce40363c165d` |
| 3.14.7 | `965965797880` | `eb26e9990435` |
| 3.15.3 | `f61550c27dfb` | `3561f714a154` |

This demonstrates candidate separation. No SGLang worker was observed, the release path was never called, and this comparison says nothing about the correctness of the memory release. The [five-worker lab](../README.md) tests actual behavior on a separate, self-contained policy.
