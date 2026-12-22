"""Optional stdio MCP adapter. The web app runs the tools in process."""

from __future__ import annotations

import json
import sys

from .catalog import Catalog
from .llm import compact_for_model
from .tools import TOOL_SPECS, Tools


def main() -> None:
    import os

    from .catalog import DEFAULT_WORKBOOK

    tools = Tools(Catalog(os.environ.get("TRACE_WORKBOOK", DEFAULT_WORKBOOK)))
    names = {t["name"] for t in TOOL_SPECS}
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        mid, method = msg.get("id"), msg.get("method")
        if mid is None:  # notification
            continue
        if method == "initialize":
            result = {
                "protocolVersion": msg.get("params", {}).get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "trace-catalog", "version": "1.0.0"},
            }
        elif method == "tools/list":
            result = {
                "tools": [
                    {"name": t["name"], "description": t["description"], "inputSchema": t["parameters"]}
                    for t in TOOL_SPECS
                ]
            }
        elif method == "tools/call":
            name = msg["params"]["name"]
            args = msg["params"].get("arguments") or {}
            if name not in names:
                out = {"error": f"unknown tool {name}"}
            else:
                try:
                    out = compact_for_model(name, tools.for_chat(name, getattr(tools, name)(**args)))
                except (TypeError, KeyError, ValueError) as e:
                    out = {"error": f"bad arguments for {name}: {type(e).__name__}: {e}"}
            result = {
                "content": [{"type": "text", "text": json.dumps(out, default=str, ensure_ascii=False)}],
                "isError": "error" in out,
            }
        elif method == "ping":
            result = {}
        else:
            sys.stdout.write(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": mid,
                        "error": {"code": -32601, "message": f"unknown method {method}"},
                    }
                )
                + "\n"
            )
            sys.stdout.flush()
            continue
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": result}) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
