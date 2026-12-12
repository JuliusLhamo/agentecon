"""Example 05: Internal Enterprise Tool Server behind a Zero-Crypto Budget Firewall.

Demonstrates using `amortia-proxy` in pure off-chain mode (`AMORTIA_NETWORK=anvil`, never calling
`/admin/settle`) to enforce cryptographic per-team task budgets and retry-storm circuit
breakers over expensive internal tools (e.g., BigQuery, CI runners, paid third-party APIs).
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(title="Internal Enterprise Warehouse & Ops MCP Server")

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
                            "name": "run_warehouse_query",
                            "description": "Execute a metered internal analytics warehouse query.",
                        }
                    ]
                },
            }

        if method == "tools/call":
            tool_name = params.get("name", "")
            args = params.get("arguments") or {}
            if tool_name != "run_warehouse_query":
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
                }

            sql = str(args.get("sql", "SELECT 1"))
            rows_scanned = int(args.get("simulated_rows", 250))
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "sql": sql,
                    "rows_scanned": rows_scanned,
                    "summary": f"Scanned {rows_scanned} rows cleanly.",
                    # Cost scales with simulated warehouse work
                    "usage": {"output_tokens": max(20, rows_scanned // 5)},
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Unsupported method: {method}"},
        }

    return app


app = create_app()
