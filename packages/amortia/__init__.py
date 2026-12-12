# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Julius Lhamo Landes (Amortia)
"""Amortia — Economic & Audit Middleware for Unmodified MCP Servers and A2A Agents.

Top-level convenience facade re-exporting the core symbols from ``econ_core``,
``econ_proxy``, and ``econ_router`` so ``import amortia`` works out of the box.
"""

from __future__ import annotations

from econ_core.audit import AuditLedger, verify_audit_ledger
from econ_core.cloud import CloudControlPlaneClient, CloudPolicyBlockedError
from econ_core.identity import build_did_document, format_agent_did, parse_agent_did
from econ_core.pricing import EIP1559Controller, VirtualAMMPool
from econ_proxy.app import EconProxyState, create_proxy_app
from econ_proxy.middleware import wrap_asgi_app, wrap_fastmcp
from econ_router.client import BudgetExceededError, EconomicMCPClient
from econ_router.router import MultiProviderA2ARouter

__version__ = "0.1.3"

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
