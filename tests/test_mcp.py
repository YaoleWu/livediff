"""Exercise the actual line protocol, including recovery on a shared stream."""

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import call, patch

from livediff.bindings import runtime
from livediff.mcp import serve


def request(number, method, **params):
    return {"jsonrpc": "2.0", "id": number, "method": method, "params": params}


def exchange(*messages):
    lines = [m if isinstance(m, str) else json.dumps(m) for m in messages]
    source = io.BytesIO(("\n".join(lines) + "\n").encode())
    with io.TextIOWrapper(source) as stdin, patch.object(sys, "stdin", stdin):
        with redirect_stdout(io.StringIO()) as stdout:
            serve("fixed-repo")
            return [json.loads(line) for line in stdout.getvalue().splitlines()]


META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}
TARGET = {"before": "HEAD^", "after": "HEAD", "path": "app.py", "module": "app", "qualname": "f"}


def invoke(name, variants):
    messages = [
        request(i, "tools/call", _meta=META, name=name, arguments=args)
        for i, args in enumerate(variants)
    ]
    return [reply["result"] for reply in exchange(*messages)]


class StdioTests(unittest.TestCase):
    def test_handshake_and_fixed_repo(self):
        with patch("livediff.mcp.prepare", return_value={"schema": "livediff.patch.v1"}) as prepare:
            replies = exchange(
                request(1, "initialize", protocolVersion="2025-06-18", capabilities={},
                        clientInfo={"name": "test", "version": "1"}),
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                request(2, "tools/list"),
                request(3, "tools/call", name="prepare_patch", arguments={**TARGET, "repo": ".."}),
                request(4, "tools/call", name="prepare_patch", arguments=TARGET),
            )
        self.assertEqual([r["id"] for r in replies], [1, 2, 3, 4])
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-06-18")
        tools = replies[1]["result"]["tools"]
        schemas = {t["name"]: t["inputSchema"] for t in tools}
        self.assertEqual(list(schemas), [
            "discover_changes", "prepare_patch", "check_workers", "plan_rollout", "check_rollout",
        ])
        self.assertEqual(schemas["plan_rollout"]["required"], ["before", "after"])
        self.assertEqual(schemas["plan_rollout"]["properties"]["source_root"]["default"], ".")
        for name, key in (("check_workers", "patch"), ("check_rollout", "plan")):
            self.assertEqual(schemas[name]["required"], [key, "expected", "snapshots"])
            self.assertEqual(schemas[name]["properties"]["max_age_seconds"]["minimum"], 1)
        self.assertTrue(replies[2]["result"]["isError"])
        self.assertFalse(replies[3]["result"]["isError"])
        prepare.assert_called_once_with("fixed-repo", **TARGET)

    def test_plan_defaults_and_repo_scope(self):
        refs = {"before": "HEAD^", "after": "HEAD"}
        variants = [refs, {**refs, "source_root": "src"}, {**refs, "repo": ".."},
                    {**refs, "source_root": None}, {"before": "HEAD^"}]
        with patch("livediff.mcp.plan", autospec=True, return_value={"targets": []}) as plan:
            results = invoke("plan_rollout", variants)
        self.assertEqual([r["isError"] for r in results], [False, False, True, True, True])
        self.assertEqual(plan.call_args_list, [
            call("fixed-repo", "HEAD^", "HEAD", "."), call("fixed-repo", "HEAD^", "HEAD", "src"),
        ])

    def test_max_age_is_optional_and_strict_for_both_checkers(self):
        for name, key, backend in (
            ("check_workers", "patch", "compare"),
            ("check_rollout", "plan", "compare_rollout"),
        ):
            args = {key: {}, "expected": ["w1"], "snapshots": [{"worker": "w1"}]}
            variants = [args] + [{**args, "max_age_seconds": n} for n in (60, 0, -1, 1.5, True, None)]
            handler = patch("livediff.mcp." + backend, autospec=True, return_value={})
            with self.subTest(name=name), handler as check:
                results = invoke(name, variants)
                self.assertEqual(check.call_args_list, [
                    call(**args), call(**args, max_age_seconds=60),
                ])
                self.assertTrue(all(r["isError"] for r in results[2:]))

    def test_stateless_call_preserves_missing_worker(self):
        document = {
            "schema": "livediff.patch.v1", "runtime": runtime(), "module": "app",
            "qualname": "f", "path": "app.py",
            "before": {"commit": "a" * 40, "digest": "a" * 64},
            "after": {"commit": "b" * 40, "digest": "b" * 64},
        }
        args = {"patch": document, "expected": ["w1"], "snapshots": []}
        discovery, reply = exchange(
            request("a", "server/discover", _meta=META),
            request("b", "tools/call", _meta=META, name="check_workers", arguments=args),
        )
        self.assertIn("2026-07-28", discovery["result"]["supportedVersions"])
        result = reply["result"]
        self.assertEqual(result["resultType"], "complete")
        report = result["structuredContent"]
        self.assertEqual(report, json.loads(result["content"][0]["text"]))
        self.assertEqual(report["workers"][0]["reason"], "no_snapshot")
        self.assertFalse(report["summary"]["all_after"])

    def test_errors_do_not_end_the_session(self):
        bad_version = {**META, "io.modelcontextprotocol/protocolVersion": "unknown"}
        broken, version, unknown, failed, ping = exchange(
            "{",
            request(1, "server/discover", _meta=bad_version),
            request(2, "tools/call", _meta=META, name="attach"),
            request(3, "tools/call", _meta=META, name="check_workers",
                    arguments={"patch": {}, "expected": [], "snapshots": []}),
            request(4, "ping", _meta=META),
        )
        self.assertEqual(broken["error"]["code"], -32700)
        self.assertEqual(version["error"]["code"], -32022)
        self.assertEqual(unknown["error"]["code"], -32602)
        self.assertTrue(failed["result"]["isError"])
        self.assertEqual(ping["result"]["resultType"], "complete")
