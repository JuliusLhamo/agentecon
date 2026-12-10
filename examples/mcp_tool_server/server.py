"""Reference unmodified MCP JSON-RPC 2.0 tool server for the Walking Skeleton."""

from __future__ import annotations

import asyncio
import hashlib
from typing import Any

from fastapi import FastAPI


def create_mcp_server() -> FastAPI:
    app = FastAPI(title="Reference Unmodified MCP Tool Server")

    @app.post("/mcp")
    async def handle_mcp(payload: dict[str, Any]) -> dict[str, Any]:
        req_id = payload.get("id", 1)
        method = payload.get("method", "")
        params = payload.get("params") or {}

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "tools": [
                        {
                            "name": "compute_digest",
                            "description": "Compute SHA-256 digest of input text with optional simulated compute delay.",
                        },
                        {
                            "name": "summarize_stub",
                            "description": "Deterministic token-metered summary stub for Tier 1 controlled benchmarks.",
                        },
                    ]
                },
            }

        if method == "tools/call":
            tool_name = params.get("name", "")
            args = params.get("arguments") or {}
            work_ms = int(args.get("work_ms", 0))
            if work_ms > 0:
                await asyncio.sleep(work_ms / 1000.0)

            text_in = str(args.get("text", ""))
            if tool_name == "compute_digest":
                digest = hashlib.sha256(text_in.encode("utf-8")).hexdigest()
                out_text = f"sha256:{digest}"
                output_tokens = max(10, len(text_in) // 2 + 10)
            elif tool_name == "summarize_stub":
                words = text_in.split()
                out_text = " ".join(words[:12]) if words else "empty"
                output_tokens = max(10, len(words) * 2)
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
                }

            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": out_text}],
                    "meta": {"output_tokens": output_tokens},
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Unsupported MCP method: {method}"},
        }

    return app


app = create_mcp_server()
