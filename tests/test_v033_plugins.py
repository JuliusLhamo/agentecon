"""Tests for v0.3.3 developer adoption plug-ins:

1. 1-line `wrap_asgi_app` & `wrap_fastmcp` in-process ASGI middleware (zero Docker sidecar).
2. `amortia-bridge` stdio <-> paid HTTP MCP bridge for Claude Desktop, Cursor, Windsurf, Cline.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from amortia.core.audit import verify_audit_ledger
from amortia.proxy import wrap_asgi_app, wrap_fastmcp
from amortia.router.mcp_bridge import MCPEconBridge, format_claude_desktop_config

CLIENT_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
PROVIDER_PK = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"


def _make_unmodified_mcp_app() -> FastAPI:
    mcp = FastAPI()

    @mcp.post("/mcp")
    async def handle_mcp(payload: dict[str, Any]) -> dict[str, Any]:
        method = payload.get("method")
        req_id = payload.get("id")
        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "tools": [
                        {"name": "risk_score", "description": "Score DeFi pool health factor"}
                    ]
                },
            }
        if method == "tools/call":
            args = (payload.get("params") or {}).get("arguments") or {}
            pool = args.get("pool", "USDC/ETH")
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Pool {pool}: health_factor=1.82"}],
                    "meta": {"output_tokens": 20},
                },
            }
        return {"jsonrpc": "2.0", "id": req_id, "result": {"ok": True}}

    return mcp


class _FakeFastMCP:
    """Duck-typed FastMCP object exposing `.streamable_http_app()`."""

    def __init__(self, asgi: FastAPI) -> None:
        self._asgi = asgi

    def streamable_http_app(self) -> FastAPI:
        return self._asgi


@pytest.mark.asyncio
async def test_wrap_asgi_app_and_wrap_fastmcp_in_process(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'mw_vouchers.db'}"
    raw_mcp = _make_unmodified_mcp_app()
    wrapped = wrap_fastmcp(
        _FakeFastMCP(raw_mcp),
        provider_private_key=PROVIDER_PK,
        network="base-sepolia",
        pricing_mode="eip1559",
        initial_unit_price_wei=100_000,
        storage_url=db_url,
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=wrapped), base_url="http://inproc"
    ) as client:
        # W3C DID document, Prometheus /metrics, and free tools/list work out of the box
        did_doc = (await client.get("/.well-known/did.json")).json()
        assert did_doc["id"].startswith("did:erc8004:84532:")

        tools = (
            await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        ).json()
        assert tools["result"]["tools"][0]["name"] == "risk_score"

        # Unpaid tools/call is challenged with HTTP 402
        r402 = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "risk_score", "arguments": {"pool": "USDC/ETH"}},
            },
        )
        assert r402.status_code == 402
        assert r402.json()["x402"]["pricing_mode"] == "eip1559"

        metrics = (await client.get("/metrics")).text
        assert 'status_code="402"' in metrics

    wrapped.state.econ_state.store.close()


@pytest.mark.asyncio
async def test_mcp_econ_bridge_stdio_flow_audit_ledger_and_budget_cap(tmp_path: Path) -> None:
    audit_path = tmp_path / "claude_stdio_audit.jsonl"
    wrapped = wrap_asgi_app(
        _make_unmodified_mcp_app(),
        provider_private_key=PROVIDER_PK,
        network="base-sepolia",
        pricing_mode="eip1559",
        initial_unit_price_wei=100_000,
    )

    # Budget allows exactly 1 call (2 units = 200k wei; cap = 600k wei < 2nd pre-auth of 500k+200k)
    bridge = MCPEconBridge(
        remote_url="http://remote-mcp",
        client_private_key=CLIENT_PK,
        budget_wei=600_000,
        max_units_per_call=5,
        audit_log_path=audit_path,
        transport=httpx.ASGITransport(app=wrapped),
    )

    # 1. MCP initialize handshake works over stdio
    init_out = await bridge.handle_line(
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    )
    assert init_out is not None
    assert "result" in json.loads(init_out)

    # 2. JSON-RPC notification returns None (no stdout noise)
    notif_out = await bridge.handle_line(
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
    )
    assert notif_out is None

    # 3. Free tools/list passes through without spending budget
    list_out = await bridge.handle_line(
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    )
    assert list_out is not None
    assert json.loads(list_out)["result"]["tools"][0]["name"] == "risk_score"
    assert bridge.econ_client.total_spent_wei == 0

    # 4. Paid tools/call auto-negotiates HTTP 402, signs EIP-712, verifies receipt, logs JSONL
    call_out = await bridge.handle_line(
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "risk_score", "arguments": {"pool": "Base-USDC/ETH"}},
            }
        )
    )
    assert call_out is not None
    call_data = json.loads(call_out)
    assert "Base-USDC/ETH" in call_data["result"]["content"][0]["text"]
    assert bridge.econ_client.total_spent_wei == 200_000

    # Verify offline cryptographic audit ledger passes 100%
    report = verify_audit_ledger(audit_path)
    assert report.valid is True
    assert report.total_records == 1
    assert report.verified_receipts == 1

    # 5. Exceeding per-session budget returns clean JSON-RPC error -32002 (never crashes IDE!)
    over_out = await bridge.handle_line(
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "risk_score", "arguments": {"pool": "over-budget"}},
            }
        )
    )
    assert over_out is not None
    err = json.loads(over_out)["error"]
    assert err["code"] == -32002
    assert "budget exceeded" in err["message"].lower()


def test_print_claude_desktop_config_valid_json() -> None:
    raw = format_claude_desktop_config(
        server_name="defi-auditor",
        remote_url="https://auditor.example.com",
        budget_wei=5_000_000_000_000_000,
        audit_log="/tmp/audit.jsonl",
    )
    parsed = json.loads(raw)
    srv = parsed["mcpServers"]["defi-auditor"]
    assert srv["command"] == "amortia-bridge"
    assert "https://auditor.example.com" in srv["args"]
