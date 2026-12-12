"""Example 04 client: observe Virtual-AMM convex price escalation during a slot burst."""

from __future__ import annotations

import asyncio
import os

import httpx

from amortia.router.client import EconomicMCPClient

DEMO_CLIENT_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"


async def main() -> None:
    proxy_url = os.environ.get("AMORTIA_PROXY_URL", "http://localhost:8080")
    client_pk = os.environ.get("AMORTIA_CLIENT_KEY", DEMO_CLIENT_PK)

    client = EconomicMCPClient(private_key=client_pk, budget_wei=5 * 10**16, max_units_per_call=10)
    print("[Virtual-AMM Convex Slot Burst]")
    async with httpx.AsyncClient() as http:
        for i in range(1, 7):
            status_before = (await http.get(f"{proxy_url}/econ/status")).json()
            resp, receipt = await client.call_tool(
                proxy_url=proxy_url,
                tool_name="run_sandbox_math",
                arguments={"expression": f"(21 * {i}) + 100 / 4"},
                request_id=i,
            )
            print(
                f"  Job {i}: value={resp['result']['value']:.1f} "
                f"| quoted_unit_wei={status_before['unit_price_wei']} "
                f"| metered={receipt.actual_cost} wei"
            )


if __name__ == "__main__":
    asyncio.run(main())
