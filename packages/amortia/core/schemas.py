"""Canonical protocol schemas matching docs/protocol-notes.md and Solidity EIP-712 structs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

PricingMode = Literal["fixed", "tiered", "eip1559", "amm", "latency_pid", "priority_lanes"]
MeteringMode = Literal["legacy_output", "per_call", "per_tool", "token_asymmetric", "cost_plus", "outcome"]


@dataclass(frozen=True)
class DynamicQuote:
    """Payload embedded inside HTTP 402 Payment Required responses and A2A Agent Cards."""

    provider: str
    pricing_mode: PricingMode
    unit_price_usd: float
    min_tip_usd: float
    utilization: float
    epoch: int
    expires_at: int
    settlement_contract: str
    token_usd_price: float = 1.0


@dataclass(frozen=True)
class CumulativeVoucher:
    """Monotonic client-to-provider channel voucher with per-call max pre-authorization."""

    client: str
    provider: str
    channel_id: int
    cumulative_authorized: int
    max_call_cost: int
    nonce: int
    expiry: int
    signature: str = ""


@dataclass(frozen=True)
class TokenCumulativeVoucher:
    """ERC-20 token-denominated (e.g., Base USDC) monotonic cumulative payment voucher."""

    client: str
    provider: str
    token: str
    channel_id: int
    cumulative_authorized: int
    max_call_cost: int
    nonce: int
    expiry: int
    signature: str = ""


@dataclass(frozen=True)
class MeteredReceipt:
    """Provider-signed receipt confirming actual_cost <= max_call_cost after execution."""

    request_id: str
    client: str
    provider: str
    actual_cost: int
    completed_at: int
    output_hash: str
    signature: str = ""


@dataclass(frozen=True)
class SLACommitment:
    """Provider-signed commitment enabling objective timeout/schema challenge slashing."""

    request_id: str  # 0x-prefixed bytes32 hex
    client: str
    provider: str
    agent_id: int
    deadline_ts: int
    expected_schema_hash: str  # 0x-prefixed bytes32 hex
    signature: str = ""


@dataclass(frozen=True)
class DeliveryProof:
    """Client-signed proof of timely, schema-valid delivery used to refute false challenges."""

    request_id: str  # 0x-prefixed bytes32 hex
    client: str
    provider: str
    delivered_at: int
    actual_schema_hash: str  # 0x-prefixed bytes32 hex
    output_hash: str  # 0x-prefixed bytes32 hex
    signature: str = ""
