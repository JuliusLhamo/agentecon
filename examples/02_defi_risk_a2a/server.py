"""Example 02: Unmodified DeFi Risk-Audit A2A Specialist Agent.

Exposes a standard A2A `/.well-known/agent.json` Agent Card and `POST /a2a` (`tasks/send`).
`amortia-proxy` non-invasively injects live `x-econ` pricing, stake, and SLA metadata into the
Agent Card and enforces x402 payment + EIP-712 `X-SLA-COMMITMENT` headers.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from fastapi import FastAPI


def create_app(tier: str | None = None, latency_ms: int | None = None) -> FastAPI:
    eff_tier = (tier or os.environ.get("AGENT_TIER", "fast")).lower()
    eff_latency_ms = latency_ms if latency_ms is not None else int(os.environ.get("AGENT_LATENCY_MS", "20"))
    agent_name = f"DeFi-Risk-Auditor-{eff_tier.capitalize()}"

    app = FastAPI(title=agent_name)

    @app.get("/.well-known/agent.json")
    async def agent_card() -> dict[str, Any]:
        return {
            "name": agent_name,
            "description": "Structured DeFi protocol liquidity, slippage, and health-factor risk auditor.",
            "protocolVersion": "0.2.0",
            "capabilities": {"streaming": False},
            "skills": [
                {"id": "liquidation_risk", "name": "Liquidation & Health-Factor Audit"},
                {"id": "dex_slippage", "name": "Uniswap V2/V3 Pool Slippage Analysis"},
            ],
        }

    @app.post("/a2a")
    async def handle_a2a(payload: dict[str, Any]) -> dict[str, Any]:
        req_id = payload.get("id", 1)
        method = payload.get("method", "")
        params = payload.get("params") or {}

        if method != "tasks/send":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Unsupported A2A method: {method}"},
            }

        if eff_latency_ms > 0:
            await asyncio.sleep(eff_latency_ms / 1000.0)

        task_id = str(params.get("id", "task-0"))
        parts = params.get("message", {}).get("parts", [])
        prompt = str(parts[0].get("text", "")) if parts else ""

        audit = {
            "task_id": task_id,
            "auditor_tier": eff_tier,
            "protocol_query": prompt,
            "health_factor": 1.42 if "aave" in prompt.lower() else 2.15,
            "risk_rating": "MODERATE" if "aave" in prompt.lower() else "LOW",
            "recommended_action": "maintain_collateral_buffer",
        }
        audit_json = json.dumps(audit, sort_keys=True)

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "id": task_id,
                "status": {"state": "completed"},
                "artifacts": [{"parts": [{"type": "text", "text": audit_json}]}],
                "usage": {"output_tokens": max(20, len(audit_json) // 4)},
            },
        }

    return app


app = create_app()
