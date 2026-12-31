"""Command line frontend. JSON always goes to stdout, errors to stderr."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import __version__
from .candidates import prepare
from .report import compare


def _parser():
    parser = argparse.ArgumentParser(
        prog="livediff", description="Which Python workers still bind the old function?"
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    lab = commands.add_parser("demo", help="reproduce a mixed rollout in five disposable workers")
    lab.add_argument("--json", action="store_true", help="emit both reports and real responses")
    lab.add_argument("--export", type=Path, metavar="NEW_DIR", help="save inputs for offline replay")
    lab.add_argument("--remote", action="store_true",
                     help="use CPython remote debugging on lab children only, no fallback")

    def revisions(name, description):
        command = commands.add_parser(name, help=description)
        command.add_argument("before", help="local Git revision before the change")
        command.add_argument("after", help="local Git revision after the change")
        command.add_argument("--repo", default=".", help="repository root (default: current directory)")
        return command

    plan = revisions("plan", "prepare a multi-file rollout plan from a Git change")
    plan.add_argument("--source-root", default=".", help="repo-relative Python import root, e.g. src")
    find = revisions("discover", "list changed function bodies in one Python file")
    build = revisions("prepare", "compile two local Git blobs and emit a single-target patch")
    for command in (find, build):
        command.add_argument("--path", required=True, help="repository-relative Python source path")
    build.add_argument("--target", required=True, metavar="MODULE:QUALNAME",
                       help="e.g. cache.policy:Policy.can_reuse")

    check = commands.add_parser("check", help="compare JSON snapshots with the complete roster")
    source = check.add_mutually_exclusive_group(required=True)
    source.add_argument("--patch", type=Path, help="single target from prepare")
    source.add_argument("--plan", type=Path, help="all targets and review items from plan")
    check.add_argument("--expected", required=True, type=Path, help="JSON array of worker instance IDs")
    check.add_argument("--snapshots", required=True, type=Path, help="JSON array of voluntary samples")
    check.add_argument("--max-age-seconds", type=int, metavar="N",
                       help="reject future snapshots and those older than N seconds")
    output = check.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="emit a complete JSON report")
    output.add_argument("--html", action="store_true", help="emit standalone HTML for --plan")
    check.add_argument("--require-after", action="store_true",
                       help="exit 1 unless every worker matches after with no roster or review gaps")

    mcp = commands.add_parser("mcp", help="serve a local read-only MCP session over stdio")
    mcp.add_argument("--repo", required=True, help="fixed local repository root")
    return parser


def _show_report(report):
    patch, summary = report["patch"], report["summary"]
    print(f"{patch['module']}:{patch['qualname']}  /  CPython {patch['runtime']['version']}")
    width = max(8, max(len(r["worker"]) for r in report["workers"]))
    print()
    for row in report["workers"]:
        info = row.get("reason") or row["digest"][:12]
        print(f"  {row['worker']:<{width}}  {row['status']:<11}  {info}")
    print()
    count = summary["counts"]
    print(f"{summary['observed']}/{summary['expected']} observed   "
          f"{count['before']} before   {count['after']} after   "
          f"{count['ambiguous']} ambiguous   {count['other']} other   "
          f"{count['unobserved']} unobserved")
    if summary["unexpected"]:
        print("Outside roster: " + ", ".join(summary["unexpected"]))
    if summary["mixed"]:
        print("MIXED  Old and new bindings coexist.")
    elif summary["all_after"]:
        print("ALL AFTER  Every listed binding uniquely matches the after candidate.")
    else:
        print("INCOMPLETE  Cannot confirm the after candidate on every worker.")


def _show_rollout(report):
    plan, summary = report["plan"], report["summary"]
    print(f"LiveDiff  {plan['before'][:10]} -> {plan['after'][:10]}  /  "
          f"{summary['expected']} workers x {summary['targets']} bindings")
    if summary["workers_with_before"]:
        print("Still binding old code: " + ", ".join(summary["workers_with_before"]))
    if summary["unresolved_workers"]:
        print("Missing or inconclusive evidence: " + ", ".join(summary["unresolved_workers"]))
    for worker in report["workers"]:
        print(f"\n  {worker['worker']}  {worker['status'].upper()}")
        if worker["reason"]:
            print(f"    {worker['reason']}")
        for item in worker["bindings"]:
            reason = f"  {item['reason']}" if item["reason"] else ""
            print(f"    {item['status']:<11}  {item['module']}:{item['qualname']}{reason}")
    print(f"\n{summary['observed']}/{summary['checks']} observed   "
          f"{summary['classified']} uniquely matched   {summary['review_count']} to review")
    for item in plan["review"]:
        name = ":" + item["qualname"] if "qualname" in item else ""
        print(f"  {item['path']!r}{name}  {item['reason']}")
    if summary["unexpected"]:
        print("Outside roster: " + ", ".join(summary["unexpected"]))
    if summary["all_after"]:
        print("ALL AFTER  All planned bindings uniquely match after.")
    elif summary["mixed"]:
        print("MIXED  Both implementations are present.")
    elif summary["all_bindings_after"]:
        print("REVIEW  Bindings match after, but some changes require separate evidence.")
    else:
        print("INCOMPLETE  Cannot confirm this change across the roster.")


def _show_demo(result):
    print(f"LiveDiff  /  {result['mode']} lab")
    print("Two files overwritten in place. Same 2,048-token request after the change.")
    print()
    for worker, response in result["responses"].items():
        print(f"  {worker}  disk {response['file_sha256'][:12]}  "
              f"can_reuse={str(response['can_reuse']):<5}  billable={response['billable']}")
    print()
    _show_rollout(result["rollout"])
    if result["verified"]:
        print("worker-2 loaded the new cache policy but still bills 1,024 tokens under the old rule.")
        print("Global-only control: answers differ, yet all 3 bodies match both candidates.")
    else:
        print("REMOTE UNVERIFIED  No fallback to voluntary snapshots.")
    if result["mode"] == "voluntary":
        print("Workers provided snapshots. No remote debugging was used.")


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "demo":
            from .lab import demo

            result = demo(args.remote, args.export)
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                _show_demo(result)
            return 0 if result["verified"] else 1
        if args.command == "plan":
            from .plan import plan

            print(json.dumps(plan(args.repo, args.before, args.after, args.source_root), indent=2))
        elif args.command == "discover":
            from .discovery import discover

            print(json.dumps(discover(args.repo, args.before, args.after, args.path), indent=2))
        elif args.command == "prepare":
            module, _, qualname = args.target.partition(":")
            document = prepare(args.repo, args.before, args.after, args.path, module, qualname)
            print(json.dumps(document, indent=2))
        elif args.command == "check":
            if args.html and not args.plan:
                parser.error("--html requires --plan")
            if args.plan:
                from .rollout import compare_rollout

                check = compare_rollout
            else:
                check = compare
            report = check(_load(args.plan or args.patch), _load(args.expected), _load(args.snapshots),
                           max_age_seconds=args.max_age_seconds)
            if args.json:
                print(json.dumps(report, indent=2))
            elif args.html:
                from .html_report import render_html

                print(render_html(report))
            elif args.plan:
                _show_rollout(report)
            else:
                _show_report(report)
            if args.require_after and not report["summary"]["all_after"]:
                return 1
        elif args.command == "mcp":
            from .mcp import serve

            serve(str(Path(args.repo).resolve(strict=True)))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    return 0
