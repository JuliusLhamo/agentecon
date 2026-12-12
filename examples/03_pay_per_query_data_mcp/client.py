"""Example 03 client: free tools/list discovery + batched off-chain micro-queries."""

from __future__ import annotations

import asyncio
import os

import httpx

from amortia.router.client import EconomicMCPClient

DEMO_CLIENT_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"


async def main() -> None:
    proxy_url = os.environ.get("AMORTIA_PROXY_URL", "http://localhost:8080")
    client_pk = os.environ.get("AMORTIA_CLIENT_KEY", DEMO_CLIENT_PK)

    # 1. Free discovery passes straight through amortia-proxy with zero payment
    async with httpx.AsyncClient() as http:
        disc = await http.post(
            f"{proxy_url}/mcp",
            json={"jsonrpc": "2.0", "id": 0, "method": "tools/list"},
        )
        disc.raise_for_status()
        tools = [t["name"] for t in disc.json()["result"]["tools"]]
        print(f"[Free Discovery] Available data tools: {tools}")

    # 2. Execute multiple row-metered micro-queries over ONE cumulative EIP-712 channel
    client = EconomicMCPClient(private_key=client_pk, budget_wei=5 * 10**15, max_units_per_call=10)
    queries = [
        ("get_dex_crisis_stats", {"pair": "USDC/USDT"}),
        ("get_dex_crisis_stats", {"pair": "PEPE/WETH"}),
        ("get_block_gas_window", {"start_block": 14688000, "end_block": 22000000, "limit": 5}),
    ]
    print("\n[0-RTT Cumulative Channel Micro-Queries]")
    for idx, (tool, args) in enumerate(queries, 1):
        resp, receipt = await client.call_tool(proxy_url, tool, args, request_id=idx)
        rows = resp["result"]["rows"]
        print(
            f"  Query {idx} ({tool}) -> {len(rows)} row(s) [{resp['result']['backend']}] "
            f"| metered={receipt.actual_cost} wei"
        )

    # 3. Inspect accumulated unsettled channel balance ready for `POST /admin/settle`
    async with httpx.AsyncClient() as http:
        status = (await http.get(f"{proxy_url}/econ/status")).json()
    print(
        f"\n[Channel Telemetry] active_channels={status['active_channels']} "
        f"| total_metered_wei={status['total_metered_wei']} "
        f"| total_settled_wei={status['total_settled_wei']}"
    )


if __name__ == "__main__":
    asyncio.run(main())
