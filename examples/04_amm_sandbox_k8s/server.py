"""Example 04: Bounded-Slot Compute Sandbox MCP Server (wrapped with Virtual-AMM pricing).

Simulates a scarce stateful execution pool (e.g., code sandbox or headless browser slots)
protected by an `asyncio.Semaphore(MAX_SLOTS)` and a safe AST arithmetic evaluator (no `eval()`).
"""

from __future__ import annotations

import ast
import asyncio
import operator
import os
from typing import Any

from fastapi import FastAPI

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def safe_eval_math(expr: str) -> float:
    """Safely evaluate basic arithmetic expressions via AST (no arbitrary code execution)."""

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left, right = _eval(node.left), _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ValueError("Exponent magnitude capped at 100")
            return float(_BIN_OPS[type(node.op)](left, right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return float(_UNARY_OPS[type(node.op)](_eval(node.operand)))
        raise ValueError(f"Disallowed expression node: {type(node).__name__}")

    return _eval(ast.parse(expr, mode="eval"))


def create_app(max_slots: int | None = None, job_ms: int | None = None) -> FastAPI:
    eff_slots = max_slots if max_slots is not None else int(os.environ.get("MAX_SLOTS", "2"))
    eff_job_ms = job_ms if job_ms is not None else int(os.environ.get("SANDBOX_JOB_MS", "30"))
    semaphore = asyncio.Semaphore(max(1, eff_slots))

    app = FastAPI(title="Bounded-Slot Compute Sandbox MCP Server")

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
                            "name": "run_sandbox_math",
                            "description": "Execute a bounded-slot arithmetic job in an isolated worker slot.",
                        }
                    ]
                },
            }

        if method == "tools/call":
            tool_name = params.get("name", "")
            args = params.get("arguments") or {}
            if tool_name != "run_sandbox_math":
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
                }

            expr = str(args.get("expression", "2 + 2"))
            async with semaphore:
                if eff_job_ms > 0:
                    await asyncio.sleep(eff_job_ms / 1000.0)
                try:
                    value = safe_eval_math(expr)
                except ValueError as exc:
                    return {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32602, "message": str(exc)},
                    }

            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "expression": expr,
                    "value": value,
                    "max_slots": eff_slots,
                    "usage": {"output_tokens": 30},
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Unsupported method: {method}"},
        }

    return app


app = create_app()
