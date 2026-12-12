"""Example 01 client: interactive RAG query + runaway retry-storm cutoff demo."""

from __future__ import annotations

import asyncio
import os

from amortia.router.client import (
    BudgetExceededError,
    CircuitBreakerTrippedError,
    EconomicMCPClient,
)

DEMO_CLIENT_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"


async def main() -> None:
    proxy_url = os.environ.get("AMORTIA_PROXY_URL", "http://localhost:8080")
    client_pk = os.environ.get("AMORTIA_CLIENT_KEY", DEMO_CLIENT_PK)

    # 1. Normal interactive agent call with a comfortable task budget
    client = EconomicMCPClient(private_key=client_pk, budget_wei=5 * 10**15, max_units_per_call=10)
    resp, receipt = await client.call_tool(
        proxy_url=proxy_url,
        tool_name="rag_query",
        arguments={"query": "How does EIP-1559 keep agent utilization stable?"},
    )
    print("[Normal RAG Query]")
    print("  Sources :", resp["result"]["sources"])
    print("  Answer  :", resp["result"]["content"][0]["text"][:120], "...")
    print("  Cost wei:", receipt.actual_cost, "| Receipt hash:", receipt.output_hash[:18] + "...")

    # 2. Simulated malfunctioning retry loop with a tight task budget cap
    loop_client = EconomicMCPClient(private_key=client_pk, budget_wei=15 * 10**14, max_units_per_call=8)
    print("\n[Runaway Retry-Loop Shield]")
    for attempt in range(1, 15):
        try:
            _, rec = await loop_client.call_tool(
                proxy_url=proxy_url,
                tool_name="rag_query",
                arguments={"query": "Explain L2 batch settlement gas compression"},
                request_id=attempt,
            )
            print(f"  Attempt {attempt:2d}: paid {rec.actual_cost} wei (total={loop_client.total_spent_wei})")
        except (BudgetExceededError, CircuitBreakerTrippedError) as exc:
            print(f"  Attempt {attempt:2d}: HALTED by EconomicMCPClient circuit breaker -> {exc}")
            break


if __name__ == "__main__":
    asyncio.run(main())
