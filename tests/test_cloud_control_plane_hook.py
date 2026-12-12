# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Julius Lhamo Landes (Amortia)
"""End-to-end tests for optional Amortia Cloud live Kill-Switch, Spend Firewall & WORM ingest."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI, Header, HTTPException

from amortia.core.cloud import CloudControlPlaneClient, CloudPolicyBlockedError
from amortia.proxy.app import EconProxyState, create_proxy_app
from amortia.router.client import EconomicMCPClient

PROVIDER_PK = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
CLIENT_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
DUMMY_CONTRACT = "0x0000000000000000000000000000000000001234"
VALID_API_KEY = "amk_live_test_secret_1234567890abcdef"


def _make_mock_upstream_mcp() -> tuple[FastAPI, dict[str, int]]:
    hits = {"calls": 0}
    upstream = FastAPI()

    @upstream.post("/mcp")
    async def mcp_endpoint(payload: dict) -> dict:
        hits["calls"] += 1
        return {
            "jsonrpc": "2.0",
            "id": payload.get("id", 1),
            "result": {"content": [{"type": "text", "text": "verified upstream result"}]},
        }

    return upstream, hits


def _make_mock_cloud_control_plane() -> tuple[FastAPI, dict]:
    state = {
        "paused": False,
        "daily_cap_usd": 1.00,
        "spent_usd": 0.0,
        "ingested_receipts": [],
    }
    cloud = FastAPI()

    def _check_auth(authorization: str | None) -> None:
        if authorization != f"Bearer {VALID_API_KEY}":
            raise HTTPException(status_code=401, detail="Invalid API key")

    @cloud.post("/api/v1/authorize")
    async def authorize(body: dict, authorization: str | None = Header(default=None)) -> dict:
        _check_auth(authorization)
        req_usd = float(body["requested_usd"])
        if state["paused"]:
            return {
                "allowed": False,
                "decision": "BLOCK_KILL_SWITCH",
                "reason": "Global kill-switch active",
                "remaining_budget_usd": max(0.0, state["daily_cap_usd"] - state["spent_usd"]),
            }
        if state["spent_usd"] + req_usd > state["daily_cap_usd"]:
            return {
                "allowed": False,
                "decision": "BLOCK_BUDGET_CAP",
                "reason": "Daily budget cap exceeded",
                "remaining_budget_usd": max(0.0, state["daily_cap_usd"] - state["spent_usd"]),
            }
        state["spent_usd"] += req_usd
        return {
            "allowed": True,
            "decision": "ALLOW",
            "reason": "ok",
            "remaining_budget_usd": round(state["daily_cap_usd"] - state["spent_usd"], 4),
        }

    @cloud.post("/api/v1/ingest/audit")
    async def ingest_audit(body: dict, authorization: str | None = Header(default=None)) -> dict:
        _check_auth(authorization)
        state["ingested_receipts"].append(body)
        return {"ingested": True}

    return cloud, state


@pytest.mark.asyncio
async def test_proxy_live_cloud_kill_switch_budget_cap_and_worm_ingest() -> None:
    upstream, hits = _make_mock_upstream_mcp()
    cloud_app, cloud_state = _make_mock_cloud_control_plane()

    cloud_client = CloudControlPlaneClient(
        cloud_url="http://cloud.local",
        api_key=VALID_API_KEY,
        agent_id="prod-mcp-agent",
        fail_mode="closed",
        usd_per_unit=0.10,
        transport=httpx.ASGITransport(app=cloud_app),
    )
    proxy_state = EconProxyState(
        upstream_url="http://upstream.local",
        provider_private_key=PROVIDER_PK,
        settlement_contract=DUMMY_CONTRACT,
        chain_id=31337,
        cloud_client=cloud_client,
    )
    proxy_app = create_proxy_app(proxy_state, upstream_transport=httpx.ASGITransport(app=upstream))
    mcp_client = EconomicMCPClient(
        private_key=CLIENT_PK,
        budget_wei=10**17,
        max_units_per_call=2,
        transport=httpx.ASGITransport(app=proxy_app),
    )

    # 1. Active policy -> call succeeds, upstream runs once, signed EIP-191 receipt sealed in WORM vault
    resp, receipt = await mcp_client.call_tool("http://proxy.local", "analyze", {"q": "ok"}, request_id=1)
    assert resp["result"]["content"][0]["text"] == "verified upstream result"
    assert hits["calls"] == 1
    assert len(cloud_state["ingested_receipts"]) == 1
    ingested = cloud_state["ingested_receipts"][0]
    assert ingested["agent_id"] == "prod-mcp-agent"
    assert ingested["output_hash"] == receipt.output_hash
    assert ingested["signature"] == receipt.signature

    # 2. Engage Global Kill-Switch -> next call is blocked with 429 BEFORE upstream runs!
    cloud_state["paused"] = True
    with pytest.raises(CloudPolicyBlockedError) as exc_info:
        await mcp_client.call_tool("http://proxy.local", "analyze", {"q": "blocked"}, request_id=2)
    assert exc_info.value.decision == "BLOCK_KILL_SWITCH"
    assert exc_info.value.status_code == 429
    assert hits["calls"] == 1  # Zero upstream execution!

    # 3. Resume & exhaust daily USD budget -> blocked with 402 BLOCK_BUDGET_CAP
    cloud_state["paused"] = False
    cloud_state["spent_usd"] = 0.95  # Next 2-unit call estimates $0.20 > $1.00 cap
    with pytest.raises(CloudPolicyBlockedError) as cap_exc:
        await mcp_client.call_tool("http://proxy.local", "analyze", {"q": "overcap"}, request_id=3)
    assert cap_exc.value.decision == "BLOCK_BUDGET_CAP"
    assert cap_exc.value.status_code == 402
    assert hits["calls"] == 1


@pytest.mark.asyncio
async def test_proxy_cloud_fail_mode_closed_vs_open() -> None:
    upstream, hits = _make_mock_upstream_mcp()

    def _unreachable(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("simulated control-plane outage")

    unreachable_transport = httpx.MockTransport(_unreachable)

    # 1. fail_mode="closed" blocks with HTTP 503
    closed_state = EconProxyState(
        upstream_url="http://upstream.local",
        provider_private_key=PROVIDER_PK,
        settlement_contract=DUMMY_CONTRACT,
        chain_id=31337,
        cloud_client=CloudControlPlaneClient(
            cloud_url="http://cloud.local",
            api_key=VALID_API_KEY,
            fail_mode="closed",
            transport=unreachable_transport,
        ),
    )
    closed_app = create_proxy_app(closed_state, upstream_transport=httpx.ASGITransport(app=upstream))
    c1 = EconomicMCPClient(
        private_key=CLIENT_PK,
        budget_wei=10**17,
        transport=httpx.ASGITransport(app=closed_app),
    )
    with pytest.raises(CloudPolicyBlockedError) as exc:
        await c1.call_tool("http://proxy.local", "analyze", {"q": "outage"}, request_id=1)
    assert exc.value.status_code == 503
    assert hits["calls"] == 0

    # 2. fail_mode="open" degrades gracefully and executes upstream
    open_state = EconProxyState(
        upstream_url="http://upstream.local",
        provider_private_key=PROVIDER_PK,
        settlement_contract=DUMMY_CONTRACT,
        chain_id=31337,
        cloud_client=CloudControlPlaneClient(
            cloud_url="http://cloud.local",
            api_key=VALID_API_KEY,
            fail_mode="open",
            transport=unreachable_transport,
        ),
    )
    open_app = create_proxy_app(open_state, upstream_transport=httpx.ASGITransport(app=upstream))
    c2 = EconomicMCPClient(
        private_key=CLIENT_PK,
        budget_wei=10**17,
        transport=httpx.ASGITransport(app=open_app),
    )
    resp, _ = await c2.call_tool("http://proxy.local", "analyze", {"q": "degraded-ok"}, request_id=2)
    assert resp["result"]["content"][0]["text"] == "verified upstream result"
    assert hits["calls"] == 1
