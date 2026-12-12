"""Tests for amortia-proxy CLI, network presets, /healthz, and LLM retry-storm cutoff demo."""

from __future__ import annotations

import pytest

from amortia.proxy.cli import build_app_from_args
from examples.live_llm_demo import run_retry_storm_demo


def test_econ_proxy_cli_builds_configured_app() -> None:
    args, app = build_app_from_args(
        [
            "--target",
            "http://localhost:8000",
            "--port",
            "9090",
            "--pricing",
            "amm",
            "--base-fee-wei",
            "200000000000000",
        ]
    )
    assert args.port == 9090
    assert args.pricing == "amm"
    route_paths = {getattr(r, "path", "") for r in app.routes}
    assert "/mcp" in route_paths
    assert "/a2a" in route_paths
    assert "/.well-known/agent.json" in route_paths
    assert "/healthz" in route_paths


@pytest.mark.asyncio
async def test_econ_proxy_env_vars_base_sepolia_preset_and_healthz(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import httpx

    monkeypatch.setenv("AMORTIA_TARGET", "http://upstream-mcp:8000")
    monkeypatch.setenv("AMORTIA_NETWORK", "base-sepolia")
    monkeypatch.setenv("AMORTIA_PRICING", "eip1559")
    monkeypatch.setenv("AMORTIA_PORT", "8085")
    args, app = build_app_from_args([])
    assert args.target == "http://upstream-mcp:8000"
    assert args.chain_id == 84532
    assert args.settlement_contract == "0x82120fFb9F3e073Cc34e7829E2a59295313D9417"
    assert args.sla_contract == "0x57b8217e491fE1F2d13d04fb7b56e3e08D5d1e15"
    assert args.port == 8085

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://proxy.test"
    ) as client:
        resp = await client.get("/healthz")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["chain_id"] == 84532
    assert body["pricing_mode"] == "eip1559"


@pytest.mark.asyncio
async def test_llm_retry_storm_halted_within_budget() -> None:
    res = await run_retry_storm_demo(
        max_llm_steps=10,
        protected_budget_wei=6 * 10**14,
        use_live_llm=False,
    )
    assert res.unprotected_calls == 10
    assert res.protected_calls < res.unprotected_calls
    assert res.protected_spend_wei <= res.protected_budget_wei
    assert res.protected_spend_wei < res.unprotected_spend_wei
    assert res.halted_by == "BudgetExceededError"
