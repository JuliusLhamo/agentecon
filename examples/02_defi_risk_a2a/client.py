"""Example 02 client: Multi-Provider A2A DID discovery, urgency routing, failover & audit verification."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from amortia.core.audit import verify_audit_ledger
from amortia.router.router import MultiProviderA2ARouter

DEMO_CLIENT_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"


async def main() -> None:
    fast_url = os.environ.get("FAST_PROXY_URL", "http://localhost:8080")
    econ_url = os.environ.get("ECONOMY_PROXY_URL", "http://localhost:8081")
    client_pk = os.environ.get("AMORTIA_CLIENT_KEY", DEMO_CLIENT_PK)
    audit_path = Path(os.environ.get("AMORTIA_AUDIT_LEDGER", "/tmp/defi_risk_a2a_audit.jsonl"))
    if audit_path.exists():
        audit_path.unlink()

    router = MultiProviderA2ARouter(
        private_key=client_pk,
        provider_urls=[fast_url, econ_url],
        budget_wei=5 * 10**16,
        min_stake_wei=10**17,
        max_units_per_call=12,
        verify_receipts=True,
        audit_log_path=audit_path,
    )

    discovered = await router.discover_providers()
    print(f"Discovered {len(discovered)} stake-verified A2A specialists:")
    for p in discovered:
        agent_did = p.x_econ.get("agent_did", "unassigned")
        print(
            f"  - {p.agent_name:28s} @ {p.base_url} "
            f"| did={agent_did} "
            f"| price={p.candidate.quoted_unit_price:.0f} wei "
            f"| latency={p.candidate.expected_latency_s * 1000:.0f} ms"
        )

    print("\n[Urgency-Driven Routing, Receipt Verification & Live Congestion Waves]")
    for wave in range(1, 9):
        high_urgency = wave % 2 == 1
        alpha = 5 * 10**15 if high_urgency else 10**12
        tier_label = "HIGH-URGENCY" if high_urgency else "LOW-URGENCY "
        selected, resp, receipt = await router.send_a2a_task(
            task_id=f"audit-w{wave}",
            text=f"Wave {wave}: Check Aave v3 WETH/USDC liquidation health factor",
            alpha_urgency_wei_per_s=alpha,
            gamma_risk_wei=10**14,
            request_id=wave,
        )
        state = resp["result"]["status"]["state"]
        out_hash = (receipt.output_hash or "")[:14]
        print(
            f"  Wave {wave} ({tier_label}) -> {selected} | status={state} "
            f"| paid={receipt.actual_cost} wei | output_hash={out_hash}..."
        )

    report = verify_audit_ledger(audit_path)
    print(
        f"\n[amortia-audit] PASS={report.valid} | records={report.total_records} "
        f"| receipts_verified={report.verified_receipts} "
        f"| total_metered_wei={report.total_metered_wei} | ledger={audit_path}"
    )


if __name__ == "__main__":
    asyncio.run(main())
