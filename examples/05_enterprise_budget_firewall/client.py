"""Example 05 client: zero-crypto internal budget guardrail & runaway agent cutoff."""

from __future__ import annotations

import asyncio
import os

import httpx

from amortia.router.client import (
    BudgetExceededError,
    CircuitBreakerTrippedError,
    EconomicMCPClient,
)

# Internal per-team signing key (off-chain EIP-712 accounting only; zero on-chain funds needed)
INTERNAL_TEAM_KEY = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"


async def main() -> None:
    proxy_url = os.environ.get("AMORTIA_PROXY_URL", "http://localhost:8080")
    team_key = os.environ.get("AMORTIA_CLIENT_KEY", INTERNAL_TEAM_KEY)

    # Hard task budget = 15 units at initial base fee -> guarantees runaway loops stop fast
    guard = EconomicMCPClient(
        private_key=team_key,
        budget_wei=15 * 10**14,
        max_units_per_call=6,
        max_retries_per_call=2,
    )

    print("[Internal Enterprise Budget Firewall — Zero-Blockchain Mode]")
    for step in range(1, 20):
        try:
            resp, receipt = await guard.call_tool(
                proxy_url=proxy_url,
                tool_name="run_warehouse_query",
                arguments={"sql": f"SELECT count(*) FROM events WHERE day = {step}", "simulated_rows": 250},
                request_id=step,
            )
            print(
                f"  Query {step:2d}: {resp['result']['summary']} "
                f"| internal_units_charged={receipt.actual_cost} "
                f"| cumulative={guard.total_spent_wei}/{guard.budget_wei}"
            )
        except (BudgetExceededError, CircuitBreakerTrippedError) as exc:
            print(f"  Query {step:2d}: [ALERT] Agent task halted by budget firewall -> {exc}")
            break

    async with httpx.AsyncClient() as http:
        status = (await http.get(f"{proxy_url}/econ/status")).json()
    print(
        f"\n[Chargeback Telemetry] unit_price={status['unit_price_wei']} "
        f"| active_team_channels={status['active_channels']} "
        f"| total_internal_spend={status['total_metered_wei']}"
    )


if __name__ == "__main__":
    asyncio.run(main())
