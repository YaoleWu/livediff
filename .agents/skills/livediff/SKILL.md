---
name: livediff
description: Identify CPython workers still binding old or mixed functions after a PR, using local Git, an independent roster and voluntary LiveDiff snapshots. Use for rollout drift and incomplete worker coverage.
---

# LiveDiff

Verify the repository and the landed change. Compare the actual before and after revisions, using the appropriate parent of a merge or squash. Check that the worker interpreter and optimization level match candidate preparation.

## Choose the scope

For a PR, use `plan_rollout(before, after, source_root)` followed by `check_rollout(plan, expected, snapshots, max_age_seconds)`. The import root is relative to the repository. Verify the module names against the deployment. Review added, removed, unsupported, non-Python and scope-level changes. Never drop review items to pass a gate.

Use MCP only when configured for the correct local repository. Pass the approved JSON inline. For larger inputs or without MCP, use the equivalent CLI from a LiveDiff checkout or installed environment. Use a fresh output path and stop on failed preparation.

```sh
python3 -m livediff plan "$before" "$after" --repo "$repo" --source-root "$root" > "$new_plan_file"
python3 -m livediff check --plan "$new_plan_file" --expected "$roster_file" \
  --snapshots "$samples_file" --max-age-seconds "$max_age" --json
```

For a single file, `discover_changes(before, after, path)` lists changed bodies. For a specific binding, use `prepare_patch(before, after, path, module, qualname)` and `check_workers(patch, expected, snapshots)`. Restrict conclusions to the checked scope.

## Preserve evidence

Use the independent roster of instance IDs, including nonresponders. Keep one generation and one trusted capture window per worker. For current-state questions, verify freshness against a justified window and check clock alignment. For historical replay, omit the optional age limit and label the observation time. Never infer the roster from responders, reuse stale evidence as current, relabel samples or invent observations.

If snapshots are missing, return the available plan and the missing scope. An authorized diagnostics owner can provide voluntary samples. Do not import candidates, attach to processes, retry denied access, change debug settings, restart workers or reload modules. A demo only proves its fixture.

## Answer the operator

Lead with `summary.workers_with_before`, including mixed workers. For each, list the old functions. Name unresolved workers, their reasons and any unexpected IDs. A worker can be in both lists. Separate the worker count from observed and uniquely classified bindings over all expected checks. Include capture time, scope and review items.

`ambiguous` matches both candidates. `other` matches neither. `all_bindings_after` can be true while `all_after` is false because changes still require review. A full match covers the supplied bindings at capture time. It cannot establish an entire revision, retained aliases, request execution or correctness.
