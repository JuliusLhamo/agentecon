"""End-to-end ASGI integration tests for all 5 real-world examples and their YAML manifests."""

from __future__ import annotations

import pathlib

import httpx
import pytest
import yaml

from amortia.proxy.app import EconProxyState, create_proxy_app
from amortia.router.client import BudgetExceededError, EconomicMCPClient
from amortia.router.router import MultiProviderA2ARouter
from examples import (  # noqa: F401
    __name__ as _examples_pkg,
)

PROVIDER_PK_1 = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
PROVIDER_PK_2 = "0x5de4111afa1a4b94908f83103eb1f1706367c2e68ca870fc3fb9a804cdab365a"
CLIENT_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
BASE_SEPOLIA_ESCROW = "0x82120fFb9F3e073Cc34e7829E2a59295313D9417"
BASE_SEPOLIA_SLA = "0x57b8217e491fE1F2d13d04fb7b56e3e08D5d1e15"


def _wrap_in_proxy(
    upstream_app,
    *,
    provider_pk: str = PROVIDER_PK_1,
    pricing_mode: str = "eip1559",
    base_fee_wei: int = 10**14,
    estimated_latency_s: float = 0.05,
    sla_contract: str | None = BASE_SEPOLIA_SLA,
):
    state = EconProxyState(
        upstream_url="http://upstream.local",
        provider_private_key=provider_pk,
        settlement_contract=BASE_SEPOLIA_ESCROW,
        chain_id=84532,
        pricing_mode=pricing_mode,
        initial_unit_price_wei=base_fee_wei,
        max_capacity=4.0,
        epoch_calls_window=2,
        estimated_latency_s=estimated_latency_s,
        sla_contract=sla_contract,
    )
    return create_proxy_app(state, upstream_transport=httpx.ASGITransport(app=upstream_app))


@pytest.mark.asyncio
async def test_example01_gpu_rag_mcp_and_retry_cutoff() -> None:
    import importlib

    mod = importlib.import_module("examples.01_gpu_rag_mcp.server")
    proxy = _wrap_in_proxy(mod.create_app())
    transport = httpx.ASGITransport(app=proxy)

    client = EconomicMCPClient(CLIENT_PK, budget_wei=5 * 10**15, max_units_per_call=12, transport=transport)
    resp, receipt = await client.call_tool(
        "http://proxy.local",
        "rag_query",
        {"query": "EIP-1559 agent utilization stability"},
    )
    assert "doc-eip1559" in resp["result"]["sources"]
    assert receipt.actual_cost > 0

    tight_client = EconomicMCPClient(CLIENT_PK, budget_wei=10**14, max_units_per_call=10, transport=transport)
    with pytest.raises(BudgetExceededError):
        await tight_client.call_tool("http://proxy.local", "rag_query", {"query": "batching"})


@pytest.mark.asyncio
async def test_example02_defi_risk_a2a_routing_and_agent_card_injection() -> None:
    import importlib

    mod = importlib.import_module("examples.02_defi_risk_a2a.server")
    fast_proxy = _wrap_in_proxy(
        mod.create_app(tier="fast", latency_ms=0),
        provider_pk=PROVIDER_PK_1,
        base_fee_wei=25 * 10**13,
        estimated_latency_s=0.02,
    )
    economy_proxy = _wrap_in_proxy(
        mod.create_app(tier="economy", latency_ms=0),
        provider_pk=PROVIDER_PK_2,
        pricing_mode="amm",
        base_fee_wei=8 * 10**13,
        estimated_latency_s=0.25,
    )

    transports = {
        "http://fast.local": httpx.ASGITransport(app=fast_proxy),
        "http://econ.local": httpx.ASGITransport(app=economy_proxy),
    }
    router = MultiProviderA2ARouter(
        private_key=CLIENT_PK,
        provider_urls=["http://fast.local", "http://econ.local"],
        budget_wei=5 * 10**16,
        min_stake_wei=10**17,
        max_units_per_call=12,
        transports=transports,
    )
    discovered = await router.discover_providers()
    assert len(discovered) == 2

    high_url, high_resp, _ = await router.send_a2a_task(
        task_id="t-high",
        text="Check Aave v3 health factor",
        alpha_urgency_wei_per_s=5 * 10**15,
        gamma_risk_wei=10**14,
    )
    low_url, low_resp, _ = await router.send_a2a_task(
        task_id="t-low",
        text="Check Uniswap pool slippage",
        alpha_urgency_wei_per_s=10**12,
        gamma_risk_wei=10**14,
    )
    assert high_url == "http://fast.local"
    assert low_url == "http://econ.local"
    assert high_resp["result"]["status"]["state"] == "completed"
    assert low_resp["result"]["status"]["state"] == "completed"


@pytest.mark.asyncio
async def test_example03_pay_per_query_data_mcp() -> None:
    import importlib

    mod = importlib.import_module("examples.03_pay_per_query_data_mcp.server")
    proxy = _wrap_in_proxy(mod.create_app(), base_fee_wei=10**13)
    transport = httpx.ASGITransport(app=proxy)

    async with httpx.AsyncClient(transport=transport) as http:
        disc = await http.post("http://proxy.local/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert disc.status_code == 200
        names = [t["name"] for t in disc.json()["result"]["tools"]]
        assert "get_dex_crisis_stats" in names and "get_block_gas_window" in names

    client = EconomicMCPClient(CLIENT_PK, budget_wei=5 * 10**15, max_units_per_call=10, transport=transport)
    resp, receipt = await client.call_tool("http://proxy.local", "get_dex_crisis_stats", {"pair": "USDC/USDT"})
    assert resp["result"]["backend"] == "sqlite-demo"
    assert resp["result"]["rows"][0]["pair"] == "USDC/USDT"
    assert receipt.actual_cost > 0


@pytest.mark.asyncio
async def test_example04_amm_sandbox_mcp_and_safe_math() -> None:
    import importlib

    mod = importlib.import_module("examples.04_amm_sandbox_k8s.server")
    proxy = _wrap_in_proxy(mod.create_app(max_slots=2, job_ms=0), pricing_mode="amm")
    transport = httpx.ASGITransport(app=proxy)

    client = EconomicMCPClient(CLIENT_PK, budget_wei=5 * 10**16, max_units_per_call=10, transport=transport)
    resp, _ = await client.call_tool("http://proxy.local", "run_sandbox_math", {"expression": "(21 * 2) + 8"})
    assert resp["result"]["value"] == 50.0

    # Ensure unsafe Python builtins are rejected by the AST evaluator
    bad_resp, _ = await client.call_tool(
        "http://proxy.local",
        "run_sandbox_math",
        {"expression": "__import__('os').system('id')"},
        request_id=2,
    )
    assert "error" in bad_resp


@pytest.mark.asyncio
async def test_example05_enterprise_budget_firewall() -> None:
    import importlib

    mod = importlib.import_module("examples.05_enterprise_budget_firewall.server")
    proxy = _wrap_in_proxy(mod.create_app(), sla_contract=None)
    transport = httpx.ASGITransport(app=proxy)

    client = EconomicMCPClient(CLIENT_PK, budget_wei=12 * 10**14, max_units_per_call=6, transport=transport)
    completed = 0
    halted = False
    for step in range(1, 10):
        try:
            resp, _ = await client.call_tool(
                "http://proxy.local",
                "run_warehouse_query",
                {"sql": "SELECT 1", "simulated_rows": 250},
                request_id=step,
            )
            assert resp["result"]["rows_scanned"] == 250
            completed += 1
        except BudgetExceededError:
            halted = True
            break
    assert completed >= 1
    assert halted is True


def test_all_example_yaml_manifests_parse_cleanly() -> None:
    root = pathlib.Path(__file__).resolve().parents[1] / "examples"
    yaml_files = sorted(list(root.glob("*/docker-compose.yml")) + list(root.glob("*/k8s-sidecar.yaml")))
    assert len(yaml_files) == 7
    for path in yaml_files:
        docs = list(yaml.safe_load_all(path.read_text(encoding="utf-8")))
        assert all(isinstance(d, dict) for d in docs), f"Invalid YAML doc in {path}"
