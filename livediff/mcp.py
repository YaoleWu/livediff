"""Local MCP stdio adapter. Only the launcher can select a repository."""

import json
import sys

from . import __version__
from .candidates import prepare
from .discovery import discover
from .plan import plan
from .report import compare
from .rollout import compare_rollout

_CURRENT = "2026-07-28"
_HANDSHAKE = ("2025-11-25", "2025-06-18")
_VERSIONS = [_CURRENT, *_HANDSHAKE]
_INFO = {"name": "livediff", "version": __version__}
_CAPABILITIES = {"tools": {}}
_PREFIX = "io.modelcontextprotocol/"
_STRING = {"type": "string", "minLength": 1}
_SAMPLES = {
    "expected": {"type": "array", "items": _STRING, "minItems": 1, "uniqueItems": True},
    "snapshots": {
        "type": "array", "items": {"type": "object"},
        "description": "Flat list of inline livediff.snapshot.v1 records. Never invent samples.",
    },
}
_FRESHNESS = {
    "max_age_seconds": {
        "type": "integer", "minimum": 1,
        "description": "Count older snapshots as unobserved. Omit to compare historical evidence.",
    },
}
_DEFAULT_ROOT = "."


def _tool(name: str, description: str, required: dict, optional: dict | None = None) -> dict:
    return {
        "name": name,
        "description": description,
        "annotations": {"readOnlyHint": True, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": required | (optional or {}),
            "required": list(required),
            "additionalProperties": False,
        },
    }


_TOOLS = [
    _tool(
        "discover_changes",
        "Find changed function bodies between two local commits in one .py file. "
        "Review skipped, added and removed definitions separately. No live access.",
        {key: _STRING for key in ("before", "after", "path")},
    ),
    _tool(
        "prepare_patch",
        "Compile one function at two local Git revisions without importing it. "
        "Use a repo-relative .py path, dotted module and qualname like Cache.release.",
        {key: _STRING for key in ("before", "after", "path", "module", "qualname")},
    ),
    _tool(
        "check_workers",
        "Compare a prepare_patch result with inline LiveDiff snapshots. Include all "
        "expected worker IDs, even missing ones. No live attach.",
        {"patch": {"type": "object"}, **_SAMPLES},
        optional=_FRESHNESS,
    ),
    _tool(
        "plan_rollout",
        "Prepare changed Python function bodies across two local Git revisions. "
        "Set source_root to a repo-relative import root such as src. Review skipped changes.",
        {"before": _STRING, "after": _STRING},
        optional={"source_root": {**_STRING, "default": _DEFAULT_ROOT}},
    ),
    _tool(
        "check_rollout",
        "Compare a plan_rollout result with snapshots for every target and expected "
        "worker ID. Include missing workers in expected. No live attach.",
        {"plan": {"type": "object"}, **_SAMPLES},
        optional=_FRESHNESS,
    ),
]


def _call(repo: str, tool: dict, args: dict) -> dict:
    """Keep tool failures visible to clients that only render MCP content."""
    schema = tool["inputSchema"]
    try:
        missing = set(schema["required"]) - args.keys()
        if missing:
            raise ValueError("Missing arguments: " + ", ".join(sorted(missing)))
        if args.keys() - schema["properties"].keys():
            raise ValueError("Allowed arguments: " + ", ".join(schema["properties"]))
        if "max_age_seconds" in args:
            age = args["max_age_seconds"]
            if type(age) is not int or age < 1:
                raise ValueError("max_age_seconds must be a positive integer")
        match tool["name"]:
            case "discover_changes":
                data = discover(repo, **args)
            case "prepare_patch":
                data = prepare(repo, **args)
            case "check_workers":
                data = compare(**args)
            case "plan_rollout":
                root = args.get("source_root", _DEFAULT_ROOT)
                if not isinstance(root, str) or not root:
                    raise ValueError("source_root must be a non-empty string")
                data = plan(repo, args["before"], args["after"], root)
            case "check_rollout":
                data = compare_rollout(**args)
    except ValueError as exc:
        return {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
    return {
        "structuredContent": data,
        "content": [{"type": "text", "text": json.dumps(data, allow_nan=False)}],
        "isError": False,
    }


def _error(code: int, message: str, **data) -> dict:
    error = {"code": code, "message": message}
    if data:
        error["data"] = data
    return {"error": error}


class _Session:
    """2025 clients initialize once. 2026 clients select a version per request."""

    def __init__(self, repo: str):
        self.repo = repo
        self.state = "new"

    def handle(self, message) -> dict | None:
        if (
            not isinstance(message, dict)
            or message.get("jsonrpc") != "2.0"
            or not isinstance(message.get("method"), str)
            or ("id" in message and type(message["id"]) not in (str, int))
        ):
            return {"id": None, **_error(-32600, "Invalid request")}
        method = message["method"]
        params = message.get("params", {})
        if "id" not in message:
            if method == "notifications/initialized" and self.state == "waiting":
                self.state = "ready"
            return None
        response = {"id": message["id"]}
        if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
            return {**response, **_error(-32602, "Expected object parameters and metadata")}
        try:
            response.update(self.dispatch(method, params))
        except Exception:
            # Keep serving other requests without exposing tracebacks or repository data.
            response.update(_error(-32603, "Internal error"))
        return response

    def dispatch(self, method: str, params: dict) -> dict:
        meta = params.get("_meta", {})
        version = meta.get(_PREFIX + "protocolVersion")
        modern = version is not None
        if modern:
            if not isinstance(version, str):
                return _error(-32602, "Expected a protocol version string")
            if version != _CURRENT:
                return _error(
                    -32022, "Unsupported protocol version", supported=_VERSIONS, requested=version
                )
            if not isinstance(meta.get(_PREFIX + "clientCapabilities"), dict):
                return _error(-32602, "Missing client capabilities")
        elif method == "initialize":
            requested = params.get("protocolVersion")
            if not isinstance(requested, str) or self.state != "new":
                return _error(-32602, "Expected one initialize with protocolVersion")
            self.state = "waiting"
            version = requested if requested in _HANDSHAKE else _HANDSHAKE[0]
            return {"result": {
                "protocolVersion": version, "capabilities": _CAPABILITIES, "serverInfo": _INFO
            }}
        elif method != "ping" and self.state != "ready":
            return _error(-32002, "Initialize the session or send MCP request metadata")

        if method == "server/discover" and modern:
            result = {"supportedVersions": _VERSIONS, "capabilities": _CAPABILITIES}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": _TOOLS}
        elif method == "tools/call":
            tool = next((item for item in _TOOLS if item["name"] == params.get("name")), None)
            if tool is None:
                return _error(-32602, "Unknown tool")
            args = params.get("arguments", {})
            if not isinstance(args, dict):
                return _error(-32602, "Expected a tool arguments object")
            result = _call(self.repo, tool, args)
        else:
            return _error(-32601, "Method not found")

        if modern:
            result.update(resultType="complete", _meta={_PREFIX + "serverInfo": _INFO})
            if method in ("server/discover", "tools/list"):
                result.update(ttlMs=0, cacheScope="private")
        return {"result": result}


def serve(repo: str) -> None:
    """Read one JSON-RPC message per line, flush each reply and exit on EOF."""
    session = _Session(repo)
    for line in sys.stdin.buffer:
        try:
            request = json.loads(line.decode("utf-8"))
        except (ValueError, RecursionError):
            response = {"id": None, **_error(-32700, "Parse error")}
        else:
            response = session.handle(request)
        if response is not None:
            print(json.dumps({"jsonrpc": "2.0", **response}), flush=True)
