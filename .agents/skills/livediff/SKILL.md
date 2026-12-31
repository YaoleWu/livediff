---
name: livediff
description: Check which CPython workers bind the before or after version of a specific Python function using local Git and supplied LiveDiff snapshots. Use for rollout drift and PR verification, including incomplete worker coverage.
---

# LiveDiff

Identify the user’s repository, two local commits, relative Python file, importable module name, and direct function or method qualified name. Inspect the actual diff. Use `discover_changes(before, after, path)` or `python3 -m livediff discover BEFORE AFTER --repo REPO --path FILE` when the user gives a file without a function name. Inspect skipped, added and removed definitions separately. A file with no changed bodies can still change runtime behavior. For a squash or merge, compare the landed commit against its relevant parent. List all affected functions and changes outside their code objects. Run once per target. Keep unresolved changes explicit.

Use the operator's independent roster of worker instance IDs and a single trusted collection window. Check process generations and timestamps. Never infer expected workers from responders, relabel samples, or fabricate missing evidence. If the roster or current snapshots are unavailable, report what is missing. A demo only proves the fixture.

Prefer local MCP tools when configured for the right repository. Call `prepare_patch(before, after, path, module, qualname)` and then `check_workers(patch, expected, snapshots)`. Pass inline JSON from the approved inputs. The CLI equivalent from a LiveDiff checkout or installed environment is

```sh
python3 -m livediff prepare "$before" "$after" --repo "$repo" --path "$path" \
  --target "$module:$qualname" > "$new_patch_file"
python3 -m livediff check --patch "$new_patch_file" --expected "$roster_file" \
  --snapshots "$samples_file" --json
```

Use a fresh output path. Stop on failed preparation. Do not import candidates, attach to processes, retry denied access, change debug settings, restart workers or reload modules. An authorized in-process diagnostics owner can provide voluntary snapshots separately.

Lead with workers uniquely matching `before`, then `after`, then the unresolved IDs and reasons. Include observed and uniquely classified counts over the full roster, unexpected IDs, mixed status, target and sample time range. Treat `ambiguous` as matching both candidates and `other` as matching neither. Even `all_after` is scoped to this binding and the supplied evidence. It cannot prove an entire revision, retained aliases, request execution or correctness.
