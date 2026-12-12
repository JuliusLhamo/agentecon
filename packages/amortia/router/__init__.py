# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Julius Lhamo Landes (Amortia)
"""Client Economic Router SDK & stdio MCP bridge for Amortia."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderCandidate:
    provider_id: str
    endpoint: str
    quoted_unit_price: float
    expected_latency_s: float
    failure_risk: float
    staked_collateral: float


def score_provider(
    candidate: ProviderCandidate,
    alpha_urgency: float,
    gamma_risk: float,
    estimated_units: float = 1.0,
) -> float:
    """Compute perceived agent disutility C_i(j) = alpha_i * l_j + p_j * units + gamma_i * rho_j."""
    return (
        alpha_urgency * candidate.expected_latency_s
        + candidate.quoted_unit_price * estimated_units
        + gamma_risk * candidate.failure_risk
    )
