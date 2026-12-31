"""Exercise the actual line protocol, including recovery on a shared stream."""

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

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
        self.assertEqual([t["name"] for t in tools], ["discover_changes", "prepare_patch", "check_workers"])
        self.assertTrue(replies[2]["result"]["isError"])
        self.assertFalse(replies[3]["result"]["isError"])
        prepare.assert_called_once_with("fixed-repo", **TARGET)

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
