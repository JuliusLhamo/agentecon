# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Julius Lhamo Landes (Amortia)
"""Provider dynamic pricing sidecar & 1-line ASGI/FastMCP middleware for MCP & A2A."""

from amortia.proxy.middleware import wrap_asgi_app, wrap_fastmcp

__all__ = ["wrap_asgi_app", "wrap_fastmcp"]
