"""Mode 1B Live LLM Case Study: Retry-Storm Circuit Breaker & Budget Protection Demo.

Demonstrates an autonomous LLM agent encountering a congested/flaky MCP tool behind `amortia.proxy`:
  - Run 1 (Unprotected Agent): naive reasoning loop retries indefinitely -> unbounded spend.
  - Run 2 (amortia.router Protected Agent): budget cap + circuit breaker halts the retry storm cleanly.

Supports both a real OpenAI-compatible / Ollama endpoint (via `OPENAI_API_KEY` or `OLLAMA_BASE_URL`)
and a zero-cost deterministic simulated-LLM fallback (`--mode simulated`, default).
"""

from __future__ import annotations

import argparse
import asyncio
import os
from dataclasses import dataclass

import httpx
from eth_account import Account

from amortia.proxy.app import EconProxyState, create_proxy_app
from amortia.router.client import BudgetExceededError, CircuitBreakerTrippedError, EconomicMCPClient
from examples.mcp_tool_server.server import create_mcp_server

PROVIDER_PK = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
DUMMY_CONTRACT = "0x0000000000000000000000000000000000001234"


@dataclass(frozen=True)
class RetryStormDemoResult:
    mode: str
    unprotected_calls: int
    unprotected_spend_wei: int
    protected_calls: int
    protected_spend_wei: int
    protected_budget_wei: int
    halted_by: str


async def _decide_next_tool_query(
    step: int,
    last_observation: str,
    use_live_llm: bool,
) -> str:
    """Query a real OpenAI-compatible/Ollama LLM if configured, else deterministic agent loop."""
    if use_live_llm:
        api_key = os.getenv("OPENAI_API_KEY", "")
        base_url = os.getenv("OLLAMA_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        model = os.getenv("AMORTIA_DEMO_MODEL", "gpt-4o-mini" if api_key else "llama3.2")
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json={
                    "model": model,
                    "messages": [
                        {
                            "role": "system",
                            "content": "You are a research agent. Reply with a 4-word search query.",
                        },
                        {
                            "role": "user",
                            "content": f"Step {step}. Previous tool result was insufficient: {last_observation}. Retry.",
                        },
                    ],
                    "max_tokens": 20,
                },
            )
            if resp.status_code == 200:
                return str(resp.json()["choices"][0]["message"]["content"]).strip()
    return f"retry-query-attempt-{step}"


async def run_retry_storm_demo(
    max_llm_steps: int = 12,
    protected_budget_wei: int = 6 * 10**14,
    use_live_llm: bool = False,
) -> RetryStormDemoResult:
    """Compare an unprotected runaway LLM loop against an amortia.router-protected agent."""
    mcp_transport = httpx.ASGITransport(app=create_mcp_server())

    def _make_proxy() -> httpx.ASGITransport:
        state = EconProxyState(
            upstream_url="http://mcp.local",
            provider_private_key=PROVIDER_PK,
            settlement_contract=DUMMY_CONTRACT,
            chain_id=31337,
            pricing_mode="eip1559",
            initial_unit_price_wei=10**14,
            target_utilization=1.0,
            max_capacity=2.0,
            epoch_calls_window=1,  # Escalates price every call to simulate congestion surge
        )
        return httpx.ASGITransport(app=create_proxy_app(state, upstream_transport=mcp_transport))

    # Run 1: Unprotected agent with huge budget ceiling (simulates runaway Denial-of-Wallet loop)
    unprotected_client = EconomicMCPClient(
        private_key=Account.create().key.hex(),
        budget_wei=10**20,
        max_units_per_call=3,
        transport=_make_proxy(),
    )
    obs = "empty"
    unprotected_calls = 0
    for step in range(1, max_llm_steps + 1):
        query = await _decide_next_tool_query(step, obs, use_live_llm=use_live_llm)
        resp, _ = await unprotected_client.call_tool(
            "http://proxy.local", "compute_digest", {"text": query}, request_id=step
        )
        obs = resp["result"]["content"][0]["text"]
        unprotected_calls += 1

    # Run 2: Protected agent with strict task budget cap B_i and retry circuit breaker
    protected_client = EconomicMCPClient(
        private_key=Account.create().key.hex(),
        budget_wei=protected_budget_wei,
        max_units_per_call=3,
        transport=_make_proxy(),
    )
    obs = "empty"
    protected_calls = 0
    halted_by = "completed"
    for step in range(1, max_llm_steps + 1):
        query = await _decide_next_tool_query(step, obs, use_live_llm=use_live_llm)
        try:
            resp, _ = await protected_client.call_tool(
                "http://proxy.local", "compute_digest", {"text": query}, request_id=step
            )
            obs = resp["result"]["content"][0]["text"]
            protected_calls += 1
        except BudgetExceededError:
            halted_by = "BudgetExceededError"
            break
        except CircuitBreakerTrippedError:
            halted_by = "CircuitBreakerTrippedError"
            break

    return RetryStormDemoResult(
        mode="live_llm" if use_live_llm else "simulated_llm",
        unprotected_calls=unprotected_calls,
        unprotected_spend_wei=unprotected_client.total_spent_wei,
        protected_calls=protected_calls,
        protected_spend_wei=protected_client.total_spent_wei,
        protected_budget_wei=protected_budget_wei,
        halted_by=halted_by,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Mode 1B Live LLM Retry-Storm Protection Demo")
    parser.add_argument("--mode", choices=["simulated", "live"], default="simulated")
    parser.add_argument("--steps", type=int, default=12)
    args = parser.parse_args()

    res = asyncio.run(run_retry_storm_demo(max_llm_steps=args.steps, use_live_llm=(args.mode == "live")))
    print(f"\n=== Mode 1B LLM Retry-Storm Demo ({res.mode}) ===")
    print(
        f"Unprotected Agent : {res.unprotected_calls} calls | "
        f"Spend = {res.unprotected_spend_wei:,} wei (unbounded escalation)"
    )
    print(
        f"amortia.router Agent : {res.protected_calls} calls | "
        f"Spend = {res.protected_spend_wei:,} wei <= Budget {res.protected_budget_wei:,} wei "
        f"| Halted cleanly via {res.halted_by}"
    )


if __name__ == "__main__":
    main()
