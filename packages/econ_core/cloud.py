# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Julius Lhamo Landes (Amortia)
"""Optional Amortia Cloud Control-Plane Client for live Spend Firewall & WORM Audit Vault.

Connects any open-source `amortia-proxy` sidecar or `econ_router` client to an Amortia Cloud
control plane (e.g., https://app.amortia.cloud or http://127.0.0.1:8099) using two env vars:

    export ECON_CLOUD_URL="https://app.amortia.cloud"
    export ECON_CLOUD_API_KEY="amk_live_..."
    export ECON_CLOUD_AGENT_ID="defi-risk-orchestrator"
    export ECON_CLOUD_FAIL_MODE="closed"   # "closed" (default) or "open"

When enabled:
  1. Pre-call:  `POST /api/v1/authorize` enforces centralized daily USD caps, DID allowlists,
     and the real-time per-agent / Global Emergency Kill-Switch before forwarding upstream.
  2. Post-call: `POST /api/v1/ingest/audit` ships the provider-signed EIP-191 receipt into
     the tamper-evident SHA-256 WORM Audit Vault (and optional Stripe Billing Meter sink).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Literal

import httpx

from econ_core.schemas import MeteredReceipt

logger = logging.getLogger("econ_core.cloud")

FailMode = Literal["closed", "open"]


class CloudPolicyBlockedError(RuntimeError):
    """Raised when the Amortia Cloud Spend Firewall or Global Kill-Switch blocks a call."""

    def __init__(self, decision: str, reason: str, status_code: int = 429) -> None:
        self.decision = decision
        self.reason = reason
        self.status_code = status_code
        super().__init__(f"[{decision}] {reason}")


@dataclass(frozen=True)
class CloudAuthDecision:
    allowed: bool
    decision: str
    reason: str
    http_status: int = 200
    remaining_budget_usd: float | None = None


def _decision_to_status(decision: str) -> int:
    if decision == "BLOCK_BUDGET_CAP":
        return 402
    if decision == "BLOCK_DID_NOT_ALLOWED":
        return 403
    if decision == "BLOCK_KILL_SWITCH":
        return 429
    return 503


class CloudControlPlaneClient:
    """Async HTTP client bridging open-source Amortia runtimes to Amortia Cloud."""

    def __init__(
        self,
        cloud_url: str,
        api_key: str,
        *,
        agent_id: str = "default-agent",
        fail_mode: FailMode = "closed",
        usd_per_unit: float = 0.05,
        stripe_customer_id: str | None = None,
        timeout_s: float = 3.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.cloud_url = cloud_url.rstrip("/")
        self.api_key = api_key.strip()
        self.agent_id = agent_id.strip() or "default-agent"
        self.fail_mode: FailMode = "open" if str(fail_mode).lower() == "open" else "closed"
        self.usd_per_unit = max(0.0, float(usd_per_unit))
        self.stripe_customer_id = (stripe_customer_id or "").strip() or None
        self.timeout_s = max(0.2, float(timeout_s))
        self._transport = transport

    @classmethod
    def from_env(
        cls,
        *,
        cloud_url: str | None = None,
        api_key: str | None = None,
        agent_id: str | None = None,
        fail_mode: str | None = None,
        usd_per_unit: float | None = None,
        stripe_customer_id: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> CloudControlPlaneClient | None:
        url = (cloud_url or os.environ.get("ECON_CLOUD_URL") or os.environ.get("AMORTIA_CLOUD_URL") or "").strip()
        key = (api_key or os.environ.get("ECON_CLOUD_API_KEY") or os.environ.get("AMORTIA_CLOUD_API_KEY") or "").strip()
        if not url or not key:
            return None
        eff_agent = (
            agent_id
            or os.environ.get("ECON_CLOUD_AGENT_ID")
            or os.environ.get("AMORTIA_CLOUD_AGENT_ID")
            or "default-agent"
        )
        raw_fm = (fail_mode or os.environ.get("ECON_CLOUD_FAIL_MODE") or "closed").strip().lower()
        eff_fm: FailMode = "open" if raw_fm == "open" else "closed"
        raw_usd = (
            usd_per_unit
            if usd_per_unit is not None
            else float(os.environ.get("ECON_CLOUD_USD_PER_UNIT", "0.05"))
        )
        eff_stripe = stripe_customer_id or os.environ.get("ECON_CLOUD_STRIPE_CUSTOMER_ID")
        return cls(
            cloud_url=url,
            api_key=key,
            agent_id=eff_agent,
            fail_mode=eff_fm,
            usd_per_unit=raw_usd,
            stripe_customer_id=eff_stripe,
            transport=transport,
        )

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        hdrs = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        if extra:
            hdrs.update(extra)
        return hdrs

    def estimate_usd(
        self,
        *,
        metered_units: float,
        raw_amount: int | None = None,
        is_usdc_token: bool = False,
    ) -> float:
        """Convert metered units or 6-decimal USDC micro-units to USD for firewall accounting."""
        if is_usdc_token and raw_amount is not None:
            return round(max(0, int(raw_amount)) / 1_000_000.0, 6)
        return round(max(0.0, float(metered_units)) * self.usd_per_unit, 6)

    async def authorize(
        self,
        *,
        provider_did: str,
        endpoint: str,
        requested_usd: float,
        agent_id: str | None = None,
    ) -> CloudAuthDecision:
        """Evaluate the remote Spend Firewall & Global Kill-Switch before forwarding a call."""
        eff_agent = (agent_id or self.agent_id).strip() or self.agent_id
        payload = {
            "agent_id": eff_agent,
            "provider_did": provider_did,
            "endpoint": endpoint,
            "requested_usd": round(max(0.0, float(requested_usd)), 6),
        }
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=self.timeout_s) as client:
                resp = await client.post(
                    f"{self.cloud_url}/api/v1/authorize",
                    headers=self._headers(),
                    json=payload,
                )
            if resp.status_code == 200:
                data = resp.json()
                allowed = bool(data.get("allowed"))
                decision = str(data.get("decision", "ALLOW" if allowed else "BLOCK_POLICY"))
                reason = str(data.get("reason", ""))
                rem = data.get("remaining_budget_usd")
                return CloudAuthDecision(
                    allowed=allowed,
                    decision=decision,
                    reason=reason,
                    http_status=200 if allowed else _decision_to_status(decision),
                    remaining_budget_usd=float(rem) if rem is not None else None,
                )
            detail = resp.text[:200]
            try:
                detail = str(resp.json().get("detail", detail))
            except ValueError:
                pass
            if resp.status_code in (401, 403, 404):
                # Misconfigured key or unknown policy always fails closed
                return CloudAuthDecision(
                    allowed=False,
                    decision="BLOCK_CONTROL_PLANE_AUTH",
                    reason=f"Control plane rejected authorization ({resp.status_code}): {detail}",
                    http_status=resp.status_code if resp.status_code in (401, 403) else 403,
                )
            raise httpx.HTTPError(f"HTTP {resp.status_code}: {detail}")
        except httpx.HTTPError as exc:
            if self.fail_mode == "open":
                logger.warning("Amortia Cloud unreachable (fail_mode=open): %s", exc)
                return CloudAuthDecision(
                    allowed=True,
                    decision="ALLOW_FAIL_OPEN",
                    reason=f"Control plane unreachable (fail-open): {exc}",
                    http_status=200,
                )
            return CloudAuthDecision(
                allowed=False,
                decision="BLOCK_CONTROL_PLANE_UNREACHABLE",
                reason=f"Control plane unreachable (fail-closed): {exc}",
                http_status=503,
            )

    async def ingest_receipt(
        self,
        *,
        provider_did: str,
        receipt: MeteredReceipt,
        actual_cost_usd: float,
        agent_id: str | None = None,
    ) -> bool:
        """Ship a provider-signed EIP-191 receipt to Amortia Cloud's WORM Audit Vault."""
        eff_agent = (agent_id or self.agent_id).strip() or self.agent_id
        payload = {
            "agent_id": eff_agent,
            "provider_did": provider_did,
            "request_id": str(receipt.request_id),
            "client": receipt.client,
            "provider": receipt.provider,
            "actual_cost": int(receipt.actual_cost),
            "actual_cost_usd": round(max(0.0, float(actual_cost_usd)), 6),
            "completed_at": int(receipt.completed_at),
            "output_hash": receipt.output_hash,
            "signature": receipt.signature,
        }
        extra = {"X-Stripe-Customer-Id": self.stripe_customer_id} if self.stripe_customer_id else None
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=self.timeout_s) as client:
                resp = await client.post(
                    f"{self.cloud_url}/api/v1/ingest/audit",
                    headers=self._headers(extra),
                    json=payload,
                )
            if resp.status_code == 200:
                return True
            logger.warning("Amortia Cloud receipt ingest returned %s: %s", resp.status_code, resp.text[:200])
            return False
        except httpx.HTTPError as exc:
            logger.warning("Amortia Cloud receipt ingest error (non-fatal): %s", exc)
            return False
