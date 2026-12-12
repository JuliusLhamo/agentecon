"""Example 06 client: generate traced EIP-1559 queries, budget cutoff & hash-chained audit log."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from amortia.core.audit import verify_audit_ledger
from amortia.router.client import (
    BudgetExceededError,
    CircuitBreakerTrippedError,
    EconomicMCPClient,
)

DEMO_CLIENT_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"


async def main() -> None:
    proxy_url = os.environ.get("AMORTIA_PROXY_URL", "http://127.0.0.1:8080")
    mlflow_ui = os.environ.get("MLFLOW_UI_URL", "http://127.0.0.1:5001")
    client_pk = os.environ.get("AMORTIA_CLIENT_KEY", DEMO_CLIENT_PK)
    audit_path = Path(os.environ.get("AMORTIA_AUDIT_LEDGER", "/tmp/mlflow_amortia_audit.jsonl"))
    if audit_path.exists():
        audit_path.unlink()

    client = EconomicMCPClient(
        private_key=client_pk,
        budget_wei=25 * 10**14,
        max_units_per_call=12,
        verify_receipts=True,
        audit_log_path=audit_path,
    )
    prompts = [
        "How does EIP-1559 keep agent utilization stable?",
        "How much L2 gas does C=15 K=500 batching save on Base Sepolia?",
        "Why do USD stablecoins outperform volatile tokens during crises?",
        "Summarize EIP-1559 stability and L2 batching together.",
        "Repeat query to trigger escalation and budget cap.",
    ]

    print(f"[MLflow Traced & Cryptographically Audited Workload -> {proxy_url}]")
    for idx, query in enumerate(prompts, 1):
        try:
            resp, receipt = await client.call_tool(
                proxy_url=proxy_url,
                tool_name="rag_query",
                arguments={"query": query},
                request_id=idx,
            )
            tokens = resp["result"]["usage"]["output_tokens"]
            out_hash = (receipt.output_hash or "")[:14]
            print(
                f"  Trace {idx}: sources={resp['result']['sources']} "
                f"| output_tokens={tokens} | paid={receipt.actual_cost} wei | output_hash={out_hash}..."
            )
        except (BudgetExceededError, CircuitBreakerTrippedError) as exc:
            print(f"  Trace {idx}: HALTED by budget circuit breaker -> {exc}")
            break

    report = verify_audit_ledger(audit_path)
    print(
        f"\n[amortia-audit] PASS={report.valid} | records={report.total_records} "
        f"| receipts_verified={report.verified_receipts} "
        f"| total_metered_wei={report.total_metered_wei} | ledger={audit_path}"
    )
    print(f"Open the MLflow GenAI Traces UI at: {mlflow_ui}")
    print("Look for experiment 'amortia-proxy-demo' -> Traces tab to inspect spans & econ.* tags.")


if __name__ == "__main__":
    asyncio.run(main())
