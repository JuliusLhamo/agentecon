"""Tests for Prometheus /metrics endpoint and Grafana/Alertmanager config validity."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from eth_account import Account
from fastapi import FastAPI

from econ_core.schemas import CumulativeVoucher
from econ_core.vouchers import encode_payment_header, sign_cumulative_voucher
from econ_proxy.app import EconProxyState, create_proxy_app

PROVIDER_PK = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
CLIENT_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
PROVIDER_ADDR = Account.from_key(PROVIDER_PK).address
CLIENT_ADDR = Account.from_key(CLIENT_PK).address
CONTRACT_ADDR = "0x82120fFb9F3e073Cc34e7829E2a59295313D9417"
CHAIN_ID = 84532


@pytest.mark.asyncio
async def test_prometheus_metrics_endpoint_tracks_402_paid_and_histograms() -> None:
    upstream = FastAPI()

    @upstream.post("/mcp")
    async def mcp(payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": payload.get("id", 1),
            "result": {"content": [{"type": "text", "text": "ok"}], "meta": {"output_tokens": 25}},
        }

    state = EconProxyState(
        upstream_url="http://upstream",
        provider_private_key=PROVIDER_PK,
        settlement_contract=CONTRACT_ADDR,
        chain_id=CHAIN_ID,
        initial_unit_price_wei=100_000,
    )
    app = create_proxy_app(state, upstream_transport=httpx.ASGITransport(app=upstream))

    voucher = sign_cumulative_voucher(
        CumulativeVoucher(
            client=CLIENT_ADDR,
            provider=PROVIDER_ADDR,
            channel_id=10,
            cumulative_authorized=1_000_000,
            max_call_cost=500_000,
            nonce=1,
            expiry=int(time.time()) + 3600,
        ),
        private_key=CLIENT_PK,
        chain_id=CHAIN_ID,
        verifying_contract=CONTRACT_ADDR,
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://proxy"
    ) as client:
        # 1. Cold 402 challenge
        r402 = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "ping"}},
        )
        assert r402.status_code == 402

        # 2. Paid 200 call
        r200 = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "ping"}},
            headers={"X-PAYMENT": encode_payment_header(voucher)},
        )
        assert r200.status_code == 200

        # 3. Scrape Prometheus /metrics
        m = await client.get("/metrics")
        assert m.status_code == 200
        assert "text/plain" in m.headers["content-type"]
        body = m.text

    assert 'agentecon_proxy_requests_total{path="/mcp",method="tools/call",status_code="402",result="402_rejected"} 1' in body
    assert 'agentecon_proxy_requests_total{path="/mcp",method="tools/call",status_code="200",result="ok"} 1' in body
    assert 'agentecon_proxy_output_tokens_total{path="/mcp"} 25' in body
    assert 'agentecon_proxy_overhead_ms_bucket{le="+Inf"} 1' in body
    assert "agentecon_proxy_active_channels 1" in body
    assert "agentecon_proxy_unsettled_wei 200000" in body


def test_grafana_dashboard_json_is_valid() -> None:
    dash_path = Path("deploy/observability/grafana-dashboard.json")
    data = json.loads(dash_path.read_text(encoding="utf-8"))
    assert data["uid"] == "agentecon-proxy-overview"
    assert len(data["panels"]) >= 8
