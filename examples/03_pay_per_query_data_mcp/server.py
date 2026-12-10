"""Example 03: Pay-Per-Query Data & Research MCP Gateway (SQLite Demo + Optional ClickHouse).

Exposes free MCP schema discovery (`tools/list`) and row-metered micro-queries (`tools/call`):
  - `get_dex_crisis_stats`: queries real DEX crisis summary metrics (embedded SQLite).
  - `get_block_gas_window`: queries Ethereum block base-fee stats from embedded SQLite by
    default, or directly from an external read-only ClickHouse server when
    `CLICKHOUSE_URL` is configured (strictly parameterized + `readonly=1`).
"""

from __future__ import annotations

import os
import sqlite3
from typing import Any

import httpx
from fastapi import FastAPI


def _init_demo_sqlite() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE dex_crises (
            pair TEXT PRIMARY KEY,
            event_name TEXT NOT NULL,
            start_block INTEGER NOT NULL,
            end_block INTEGER NOT NULL,
            max_l1_gwei REAL NOT NULL,
            swing_pct REAL NOT NULL,
            worst_haircut_pct REAL NOT NULL
        )
        """
    )
    conn.executemany(
        "INSERT INTO dex_crises VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ("PEPE/WETH", "Apr 2023 Launch Surge", 17047545, 17051145, 68.8, 16335.8, -15.1),
            ("APE/WETH", "May 2022 Otherdeed Mint", 14688000, 14690000, 8051.7, -19.7, -11.1),
            ("WLUNA/WETH", "May 2022 Terra Collapse", 14765720, 14768120, 148.9, -99.8, -98.9),
            ("USDC/USDT", "Mar 2023 SVB Depeg", 16801308, 16803708, 361.4, -11.7, -4.7),
        ],
    )
    conn.execute(
        """
        CREATE TABLE block_gas_samples (
            block_number INTEGER PRIMARY KEY,
            era TEXT NOT NULL,
            base_fee_gwei REAL NOT NULL
        )
        """
    )
    conn.executemany(
        "INSERT INTO block_gas_samples VALUES (?, ?, ?)",
        [
            (14688500, "2022 Crises (Otherdeed)", 8629.1),
            (15927500, "2022 Crises (FTX)", 182.4),
            (16803200, "2023 Quiet (SVB)", 361.4),
            (20000500, "2024 Post-Dencun (Calm)", 8.7),
            (21766000, "2025 Volatility (ETH Crash)", 49.2),
        ],
    )
    conn.commit()
    return conn


async def _query_clickhouse_blocks(
    ch_url: str,
    start_block: int,
    end_block: int,
    limit: int,
) -> list[dict[str, Any]]:
    """Parameterized read-only ClickHouse query for `blockchain.blocks FINAL`."""
    safe_start = max(0, int(start_block))
    safe_end = min(safe_start + 5000, max(safe_start, int(end_block)))
    safe_limit = max(1, min(100, int(limit)))

    sql = (
        "SELECT block_number, toFloat64(base_fee_per_gas) / 1e9 AS base_fee_gwei "
        "FROM blockchain.blocks FINAL "
        f"WHERE chain_id = 'ethereum' AND block_number BETWEEN {safe_start} AND {safe_end} "
        f"ORDER BY block_number ASC LIMIT {safe_limit} FORMAT JSON"
    )
    auth = None
    ch_user = os.environ.get("CLICKHOUSE_USER")
    ch_pass = os.environ.get("CLICKHOUSE_PASSWORD")
    if ch_user:
        auth = (ch_user, ch_pass or "")

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            ch_url,
            params={"readonly": "1"},
            content=sql.encode("utf-8"),
            auth=auth,
        )
        resp.raise_for_status()
        return list(resp.json().get("data", []))


def create_app() -> FastAPI:
    app = FastAPI(title="Unmodified Pay-Per-Query Data & Research MCP Gateway")
    db = _init_demo_sqlite()
    ch_url = os.environ.get("CLICKHOUSE_URL")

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
                            "name": "get_dex_crisis_stats",
                            "description": "Query historical DEX currency crisis summary metrics by pair.",
                        },
                        {
                            "name": "get_block_gas_window",
                            "description": "Fetch Ethereum L1 block base-fee samples (SQLite demo or live ClickHouse).",
                        },
                    ]
                },
            }

        if method == "tools/call":
            tool_name = params.get("name", "")
            args = params.get("arguments") or {}

            if tool_name == "get_dex_crisis_stats":
                pair = args.get("pair")
                if pair:
                    cur = db.execute("SELECT * FROM dex_crises WHERE pair = ?", (str(pair).upper(),))
                else:
                    cur = db.execute("SELECT * FROM dex_crises ORDER BY start_block ASC")
                rows = [dict(r) for r in cur.fetchall()]
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "backend": "sqlite-demo",
                        "rows": rows,
                        "usage": {"output_tokens": max(10, len(rows) * 10)},
                    },
                }

            if tool_name == "get_block_gas_window":
                start_block = int(args.get("start_block", 14688000))
                end_block = int(args.get("end_block", 22000000))
                limit = int(args.get("limit", 25))
                if ch_url:
                    rows = await _query_clickhouse_blocks(ch_url, start_block, end_block, limit)
                    backend = "clickhouse-readonly"
                else:
                    cur = db.execute(
                        "SELECT * FROM block_gas_samples WHERE block_number BETWEEN ? AND ? "
                        "ORDER BY block_number ASC LIMIT ?",
                        (start_block, end_block, max(1, min(100, limit))),
                    )
                    rows = [dict(r) for r in cur.fetchall()]
                    backend = "sqlite-demo"
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "backend": backend,
                        "rows": rows,
                        "usage": {"output_tokens": max(10, len(rows) * 10)},
                    },
                }

            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unknown tool: {tool_name}"},
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Unsupported method: {method}"},
        }

    return app


app = create_app()
