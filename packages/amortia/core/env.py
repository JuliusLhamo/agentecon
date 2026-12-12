# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Julius Lhamo Landes (Amortia)
"""Environment variable helper supporting ``AMORTIA_*`` with silent ``ECON_*`` fallback."""

from __future__ import annotations

import os


def get_env(name: str, default: str | None = None, *, legacy: str | None = None) -> str | None:
    """Return ``AMORTIA_*`` env var if set, falling back to its legacy ``ECON_*`` alias.

    If ``name`` starts with ``AMORTIA_`` and ``legacy`` is omitted, the corresponding
    ``ECON_<SUFFIX>`` environment variable is checked automatically as a fallback.
    """
    val = os.environ.get(name)
    if val is not None and val != "":
        return val
    legacy_name = legacy
    if legacy_name is None and name.startswith("AMORTIA_"):
        legacy_name = "ECON_" + name[len("AMORTIA_") :]
    if legacy_name:
        legacy_val = os.environ.get(legacy_name)
        if legacy_val is not None and legacy_val != "":
            return legacy_val
    return default
