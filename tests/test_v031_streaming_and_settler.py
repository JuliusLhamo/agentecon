"""Tests for v0.3.1 runtime polish: SSE streaming token metering and Guarded-DP amortia-settler."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from eth_account import Account
from fastapi import FastAPI
from fastapi.responses import StreamingResponse

from amortia.core.schemas import CumulativeVoucher, MeteredReceipt
from amortia.core.vouchers import (
    decode_receipt_header,
    encode_payment_header,
    sign_cumulative_voucher,
    verify_metered_receipt,
)
from amortia.proxy.app import EconProxyState, create_proxy_app
from amortia.proxy.settler import EconSettlerDaemon, GuardedL2StoppingPolicy

PROVIDER_PK = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
CLIENT_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
PROVIDER_ADDR = Account.from_key(PROVIDER_PK).address
CLIENT_ADDR = Account.from_key(CLIENT_PK).address
CONTRACT_ADDR = "0x82120fFb9F3e073Cc34e7829E2a59295313D9417"
CHAIN_ID = 84532


def _make_streaming_a2a_upstream() -> FastAPI:
    app = FastAPI()

    @app.post("/a2a")
    async def a2a_stream(payload: dict[str, Any]) -> StreamingResponse:
        chunks = [
            b'data: {"delta":"Analyzing Base L2 liquidity pool depth"}\n\n',
            b'data: {"delta":"Computing Uniswap slippage and health factor"}\n\n',
            b'data: {"status":"completed","usage":{"output_tokens":35}}\n\n',
        ]

        async def _gen() -> AsyncIterator[bytes]:
            for c in chunks:
                yield c

        return StreamingResponse(_gen(), media_type="text/event-stream")

    return app


@pytest.mark.asyncio
async def test_sse_streaming_metering_receipt_trailer_and_persistence(tmp_path: Path) -> None:
    db_url = f"sqlite:///{tmp_path / 'sse_vouchers.db'}"
    upstream = _make_streaming_a2a_upstream()
    state = EconProxyState(
        upstream_url="http://upstream",
        provider_private_key=PROVIDER_PK,
        settlement_contract=CONTRACT_ADDR,
        chain_id=CHAIN_ID,
        initial_unit_price_wei=100_000,
        storage_url=db_url,
    )
    app = create_proxy_app(state, upstream_transport=httpx.ASGITransport(app=upstream))

    voucher = sign_cumulative_voucher(
        CumulativeVoucher(
            client=CLIENT_ADDR,
            provider=PROVIDER_ADDR,
            channel_id=77,
            cumulative_authorized=2_000_000,
            max_call_cost=1_000_000,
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
        resp = await client.post(
            "/a2a",
            json={"jsonrpc": "2.0", "id": "sse-1", "method": "tasks/sendSubscribe", "params": {"id": "t1"}},
            headers={
                "Accept": "text/event-stream",
                "X-PAYMENT": encode_payment_header(voucher),
            },
        )
        assert resp.status_code == 200
        assert resp.headers["x-econ-streaming"] == "sse-metered-v1"
        body_bytes = resp.content

    # Separate upstream SSE chunks from the appended `event: econ-receipt` trailer
    marker = b"event: econ-receipt\n"
    assert marker in body_bytes
    upstream_bytes, trailer_part = body_bytes.split(marker, 1)
    trailer_line = trailer_part.decode("utf-8").strip()
    assert trailer_line.startswith("data: ")
    trailer = json.loads(trailer_line[len("data: ") :])

    # Verify metered units (35 output_tokens -> ceil(35/10) = 4 units -> 400,000 wei)
    assert trailer["output_tokens"] == 35
    assert trailer["metered_units"] == 4
    assert trailer["actual_cost"] == 400_000

    # Cryptographically verify signed receipt AND exact SHA-256 over streamed upstream bytes
    expected_stream_hash = "0x" + hashlib.sha256(upstream_bytes).hexdigest()
    assert trailer["output_hash"] == expected_stream_hash

    decoded_receipt: MeteredReceipt = decode_receipt_header(trailer["encoded"])
    signer = verify_metered_receipt(
        decoded_receipt,
        expected_provider=PROVIDER_ADDR,
        expected_client=CLIENT_ADDR,
        max_call_cost=1_000_000,
    )
    assert signer == PROVIDER_ADDR

    # Verify durable SQLite persistence captured the streamed charge
    persisted = state.store.get(CLIENT_ADDR, 77)
    assert persisted is not None
    assert persisted.cumulative_metered_wei == 400_000
    state.store.close()


def test_guarded_l2_stopping_policy_regimes() -> None:
    # 1. Flat calm Base L2 -> CV gate triggers immediate flush (zero overhead)
    calm_policy = GuardedL2StoppingPolicy(min_history=6, min_volatility_cv=0.12)
    for _ in range(8):
        calm_policy.observe(0.0020)
    d_calm = calm_policy.evaluate(0.00205, deferral_age=0)
    assert d_calm.settle is True
    assert d_calm.reason == "flat_fee_cv_gate"

    # 2. Volatile L2 regime -> high spike triggers OOD / Page-CUSUM emergency guard
    burst_policy = GuardedL2StoppingPolicy(min_history=6, min_volatility_cv=0.12)
    for g in [0.2, 0.35, 0.5, 0.25, 0.45, 0.6, 0.3, 0.55]:
        burst_policy.observe(g)
    d_ood = burst_policy.evaluate(4.5, deferral_age=0)
    assert d_ood.settle is True
    assert d_ood.reason == "ood_cusum_guard"

    # 3. Hard deadline forces settlement regardless of L2 fee
    d_dead = burst_policy.evaluate(2.0, deferral_age=12)
    assert d_dead.settle is True
    assert d_dead.reason == "deadline"


@pytest.mark.asyncio
async def test_econ_settler_daemon_idle_defer_and_settle() -> None:
    status_state = {"total_metered_wei": 0, "total_settled_wei": 0, "settle_calls": 0}
    rpc_gas_gwei = {"val": 0.002}

    proxy_mock = FastAPI()

    @proxy_mock.get("/econ/status")
    async def get_status() -> dict[str, Any]:
        return {
            "total_metered_wei": status_state["total_metered_wei"],
            "total_settled_wei": status_state["total_settled_wei"],
            "active_channels": 1 if status_state["total_metered_wei"] > 0 else 0,
        }

    @proxy_mock.post("/admin/settle")
    async def admin_settle() -> dict[str, Any]:
        status_state["settle_calls"] += 1
        delta = status_state["total_metered_wei"] - status_state["total_settled_wei"]
        status_state["total_settled_wei"] = status_state["total_metered_wei"]
        return {"settled": True, "channels_settled": 1, "delta_wei": delta, "tx_hash": "0xabc"}

    rpc_mock = FastAPI()

    @rpc_mock.post("/")
    async def rpc_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
        wei = int(rpc_gas_gwei["val"] * 1e9)
        return {"jsonrpc": "2.0", "id": payload.get("id", 1), "result": {"baseFeePerGas": hex(wei)}}

    daemon = EconSettlerDaemon(
        proxy_url="http://proxy",
        rpc_url="http://rpc/",
        min_unsettled_wei=100_000,
        policy=GuardedL2StoppingPolicy(min_history=6, max_defer_epochs=4),
        proxy_transport=httpx.ASGITransport(app=proxy_mock),
        rpc_transport=httpx.ASGITransport(app=rpc_mock),
    )

    # Idle when unsettled < threshold (also warms up flat L2 fee history)
    for _ in range(7):
        res_idle = await daemon.step_once()
        assert res_idle["action"] == "idle"
        assert res_idle["settled"] is False

    # Now add unsettled revenue under flat L2 gas -> CV gate flushes immediately!
    status_state["total_metered_wei"] = 500_000
    res_settle = await daemon.step_once()
    assert res_settle["action"] == "settle"
    assert res_settle["settled"] is True
    assert res_settle["decision"]["reason"] == "flat_fee_cv_gate"
    assert status_state["settle_calls"] == 1
