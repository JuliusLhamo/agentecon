# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Julius Lhamo Landes (Amortia)
"""Amortia — Economic, Identity & Audit Middleware for Unmodified MCP Servers and A2A Agents.

Top-level convenience facade re-exporting the core symbols from ``amortia.core``,
``amortia.proxy``, and ``amortia.router`` so ``import amortia`` works out of the box.
"""

from __future__ import annotations

from amortia.core.audit import AuditLedger, verify_audit_ledger
from amortia.core.cloud import CloudControlPlaneClient, CloudPolicyBlockedError
from amortia.core.identity import build_did_document, format_agent_did, parse_agent_did
from amortia.core.pricing import EIP1559Controller, VirtualAMMPool
from amortia.proxy.app import EconProxyState, create_proxy_app
from amortia.proxy.middleware import wrap_asgi_app, wrap_fastmcp
from amortia.router.client import BudgetExceededError, EconomicMCPClient
from amortia.router.router import MultiProviderA2ARouter

__version__ = "0.2.0"

__all__ = [
    "AuditLedger",
    "BudgetExceededError",
    "CloudControlPlaneClient",
    "CloudPolicyBlockedError",
    "EIP1559Controller",
    "EconProxyState",
    "EconomicMCPClient",
    "MultiProviderA2ARouter",
    "VirtualAMMPool",
    "__version__",
    "build_did_document",
    "create_proxy_app",
    "format_agent_did",
    "parse_agent_did",
    "verify_audit_ledger",
    "wrap_asgi_app",
    "wrap_fastmcp",
]
