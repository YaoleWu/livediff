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

    find = commands.add_parser("discover", help="list changed function bodies in one Python file")
    find.add_argument("before", help="local Git revision before the change")
    find.add_argument("after", help="local Git revision after the change")
    find.add_argument("--repo", default=".", help="repository root (default: current directory)")
    find.add_argument("--path", required=True, help="repository-relative Python source path")

    build = commands.add_parser("prepare", help="compile two local Git blobs and emit a JSON patch")
    build.add_argument("before", help="local Git revision before the change")
    build.add_argument("after", help="local Git revision after the change")
    build.add_argument("--repo", default=".", help="repository root (default: current directory)")
    build.add_argument("--path", required=True, help="repository-relative Python source path")
    build.add_argument("--target", required=True, metavar="MODULE:QUALNAME",
                       help="e.g. cache.policy:Policy.can_reuse")

    check = commands.add_parser("check", help="compare JSON snapshots with a patch and a full roster")
    check.add_argument("--patch", required=True, type=Path, help="JSON from prepare")
    check.add_argument("--expected", required=True, type=Path, help="JSON array of worker instance IDs")
    check.add_argument("--snapshots", required=True, type=Path, help="JSON array of voluntary samples")
    check.add_argument("--json", action="store_true", help="emit a livediff.report.v1 document")
    check.add_argument("--require-after", action="store_true",
                       help="exit 1 unless every worker uniquely matches after and roster agrees")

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


def _show_demo(result):
    print(f"LiveDiff  /  {result['mode']} lab")
    print("One file overwritten in place. Same 2,048-token request after the change.")
    print()
    for worker, response in result["responses"].items():
        print(f"  {worker}  disk {response['file_sha256'][:12]}  "
              f"can_reuse={str(response['can_reuse']):<5}  via_global={response['via_global']}")
    print()
    _show_report(result["report"])
    if result["verified"]:
        print("Control: via_global returned different answers, but all 3 bodies match both candidates.")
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
        if args.command == "discover":
            from .discovery import discover

            print(json.dumps(discover(args.repo, args.before, args.after, args.path), indent=2))
        elif args.command == "prepare":
            module, _, qualname = args.target.partition(":")
            document = prepare(args.repo, args.before, args.after, args.path, module, qualname)
            print(json.dumps(document, indent=2))
        elif args.command == "check":
            report = compare(_load(args.patch), _load(args.expected), _load(args.snapshots))
            if args.json:
                print(json.dumps(report, indent=2))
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
