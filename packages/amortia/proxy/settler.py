"""Autonomous `amortia-settler` background daemon using strictly causal Guarded L2 Optimal Stopping.

Monitors an `amortia-proxy` instance's unsettled cumulative channel balance alongside live Base L2
`baseFeePerGas`, deciding whether to trigger `POST /admin/settle` immediately or defer settlement
to save L2 execution fees without suffering breakout tail regret.

Implements the strictly causal policy validated across 57,600 real Base Mainnet blocks:
  1. Trailing volatility gate (`CV < 0.12` -> immediate flush, zero flat-fee overhead)
  2. OOD upper-quantile + Page-CUSUM upward drift guard (prevents breakout regret)
  3. Expanding-window finite-horizon Markov Bellman reservation-price threshold G*(t)
  4. Hard max-deferral deadline (`max_defer_epochs`).
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

import httpx
import numpy as np

from amortia.core.env import get_env


@dataclass(frozen=True)
class StoppingDecision:
    settle: bool
    reason: str
    current_gas_gwei: float
    threshold_gwei: float | None
    trailing_cv: float
    cusum_stat: float
    deferral_age: int


class GuardedL2StoppingPolicy:
    """Strictly causal expanding-window Markov DP with CV volatility gate & OOD/Page-CUSUM guard."""

    def __init__(
        self,
        max_defer_epochs: int = 12,
        delay_penalty_frac: float = 0.025,
        n_bins: int = 12,
        trailing_window: int = 24,
        min_history: int = 8,
        min_volatility_cv: float = 0.12,
        ood_quantile: float = 0.95,
        ood_multiplier: float = 1.25,
        cusum_k: float = 0.75,
        cusum_h: float = 4.0,
    ) -> None:
        self.max_defer_epochs = max(1, max_defer_epochs)
        self.delay_penalty_frac = delay_penalty_frac
        self.n_bins = max(4, n_bins)
        self.trailing_window = max(6, trailing_window)
        self.min_history = max(4, min_history)
        self.min_volatility_cv = min_volatility_cv
        self.ood_quantile = ood_quantile
        self.ood_multiplier = ood_multiplier
        self.cusum_k = cusum_k
        self.cusum_h = cusum_h

        self.history: list[float] = []
        self._cusum: float = 0.0

    def observe(self, gas_gwei: float) -> None:
        """Record a strictly causal L2 gas observation (gwei)."""
        val = max(1e-9, float(gas_gwei))
        if len(self.history) >= self.min_history:
            tail = np.asarray(self.history[-self.trailing_window :], dtype=float)
            mean = float(np.mean(tail))
            std = float(np.std(tail))
            z = (val - mean) / max(std, 1e-9)
            self._cusum = max(0.0, self._cusum + (z - self.cusum_k))
        self.history.append(val)

    def _compute_reservation_threshold(self, remaining_steps: int) -> float:
        series = np.asarray(self.history, dtype=float)
        edges = np.quantile(series, np.linspace(0.0, 1.0, self.n_bins + 1))
        # Deduplicate degenerate quantile edges safely
        edges = np.unique(edges)
        if len(edges) < 3:
            return float(np.median(series))

        n_states = len(edges) - 1
        centers = 0.5 * (edges[:-1] + edges[1:])
        states = np.clip(np.searchsorted(edges[1:-1], series, side="right"), 0, n_states - 1)

        # Laplace-smoothed empirical transition matrix
        counts = np.full((n_states, n_states), 0.1, dtype=float)
        for s0, s1 in itertools.pairwise(states):
            counts[s0, s1] += 1.0
        trans = counts / counts.sum(axis=1, keepdims=True)

        # Backward induction for remaining horizon
        delay_cost = self.delay_penalty_frac * float(np.mean(series))
        v = centers.copy()
        for _ in range(max(1, remaining_steps)):
            cont = delay_cost + trans @ v
            v = np.minimum(centers, cont)

        cont_now = delay_cost + trans @ v
        settle_mask = centers <= cont_now
        if not np.any(settle_mask):
            return float(centers[0])
        return float(centers[np.where(settle_mask)[0][-1]])

    def evaluate(self, current_gas_gwei: float, deferral_age: int) -> StoppingDecision:
        """Observe current gas and return a strictly causal settle/defer decision."""
        self.observe(current_gas_gwei)
        val = self.history[-1]

        if deferral_age >= self.max_defer_epochs:
            return StoppingDecision(True, "deadline", val, None, 0.0, self._cusum, deferral_age)

        if len(self.history) < self.min_history:
            return StoppingDecision(True, "warmup", val, None, 0.0, self._cusum, deferral_age)

        tail = np.asarray(self.history[-self.trailing_window :], dtype=float)
        mean = float(np.mean(tail))
        cv = float(np.std(tail) / max(mean, 1e-12))

        if cv < self.min_volatility_cv:
            return StoppingDecision(True, "flat_fee_cv_gate", val, val, cv, self._cusum, deferral_age)

        prior = np.asarray(self.history[:-1], dtype=float)
        ood_ceiling = float(np.quantile(prior[-self.trailing_window :], self.ood_quantile)) * self.ood_multiplier
        if val > ood_ceiling or self._cusum >= self.cusum_h:
            return StoppingDecision(True, "ood_cusum_guard", val, ood_ceiling, cv, self._cusum, deferral_age)

        remaining = max(1, self.max_defer_epochs - deferral_age)
        threshold = self._compute_reservation_threshold(remaining)
        if val <= threshold:
            return StoppingDecision(True, "below_reservation_threshold", val, threshold, cv, self._cusum, deferral_age)

        return StoppingDecision(False, "defer_high_l2_gas", val, threshold, cv, self._cusum, deferral_age)


async def fetch_l2_base_fee_gwei(
    rpc_url: str, transport: httpx.AsyncBaseTransport | None = None
) -> float:
    """Query current L2 baseFeePerGas (in gwei) via eth_getBlockByNumber('latest')."""
    async with httpx.AsyncClient(transport=transport, timeout=10.0) as client:
        resp = await client.post(
            rpc_url,
            json={"jsonrpc": "2.0", "id": 1, "method": "eth_getBlockByNumber", "params": ["latest", False]},
        )
        resp.raise_for_status()
        result = resp.json().get("result") or {}
        base_fee_hex = result.get("baseFeePerGas")
        if base_fee_hex:
            return int(base_fee_hex, 16) / 1e9

        gas_resp = await client.post(
            rpc_url,
            json={"jsonrpc": "2.0", "id": 2, "method": "eth_gasPrice", "params": []},
        )
        gas_resp.raise_for_status()
        return int(gas_resp.json()["result"], 16) / 1e9


class EconSettlerDaemon:
    """Coordinates periodic `/econ/status` polling, Guarded L2 DP decisions, and `/admin/settle`."""

    def __init__(
        self,
        proxy_url: str,
        rpc_url: str,
        min_unsettled_wei: int = 1,
        policy: GuardedL2StoppingPolicy | None = None,
        dry_run: bool = False,
        proxy_transport: httpx.AsyncBaseTransport | None = None,
        rpc_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.proxy_url = proxy_url.rstrip("/")
        self.rpc_url = rpc_url
        self.min_unsettled_wei = max(1, min_unsettled_wei)
        self.policy = policy or GuardedL2StoppingPolicy()
        self.dry_run = dry_run
        self._proxy_transport = proxy_transport
        self._rpc_transport = rpc_transport
        self.deferral_age = 0

    async def step_once(self) -> dict[str, Any]:
        """Run a single poll-evaluate-settle tick and return structured telemetry."""
        async with httpx.AsyncClient(transport=self._proxy_transport, timeout=15.0) as client:
            status_resp = await client.get(f"{self.proxy_url}/econ/status")
            status_resp.raise_for_status()
            status = status_resp.json()

        total_metered = int(status.get("total_metered_wei", 0))
        total_settled = int(status.get("total_settled_wei", 0))
        unsettled = max(0, total_metered - total_settled)
        gas_gwei = await fetch_l2_base_fee_gwei(self.rpc_url, transport=self._rpc_transport)

        if unsettled < self.min_unsettled_wei:
            self.policy.observe(gas_gwei)
            self.deferral_age = 0
            return {
                "ts": int(time.time()),
                "action": "idle",
                "unsettled_wei": unsettled,
                "gas_gwei": gas_gwei,
                "settled": False,
            }

        decision = self.policy.evaluate(gas_gwei, self.deferral_age)
        if not decision.settle:
            self.deferral_age += 1
            return {
                "ts": int(time.time()),
                "action": "defer",
                "unsettled_wei": unsettled,
                "decision": asdict(decision),
                "settled": False,
            }

        if self.dry_run:
            self.deferral_age = 0
            return {
                "ts": int(time.time()),
                "action": "dry_run_settle",
                "unsettled_wei": unsettled,
                "decision": asdict(decision),
                "settled": False,
            }

        async with httpx.AsyncClient(transport=self._proxy_transport, timeout=60.0) as client:
            settle_resp = await client.post(f"{self.proxy_url}/admin/settle")
            settle_resp.raise_for_status()
            settle_result = settle_resp.json()

        self.deferral_age = 0
        return {
            "ts": int(time.time()),
            "action": "settle",
            "unsettled_wei": unsettled,
            "decision": asdict(decision),
            "settled": bool(settle_result.get("settled")),
            "settle_result": settle_result,
        }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="amortia-settler",
        description="Autonomous Guarded-DP Base L2 batch settlement daemon for amortia-proxy.",
    )
    parser.add_argument(
        "--proxy-url",
        default=get_env("AMORTIA_PROXY_URL", "http://127.0.0.1:8080"),
        help="Running amortia-proxy base URL (env AMORTIA_PROXY_URL)",
    )
    parser.add_argument(
        "--rpc-url",
        default=get_env("AMORTIA_RPC_URL", "https://sepolia.base.org"),
        help="Base L2 JSON-RPC URL for live baseFeePerGas polling (env AMORTIA_RPC_URL)",
    )
    parser.add_argument(
        "--min-unsettled-wei",
        type=int,
        default=int(get_env("AMORTIA_MIN_UNSETTLED_WEI", str(10**14)) or str(10**14)),
        help="Minimum unsettled balance before settlement is considered (default: 1e14)",
    )
    parser.add_argument(
        "--max-defer-epochs",
        type=int,
        default=int(get_env("AMORTIA_MAX_DEFER_EPOCHS", "12") or "12"),
        help="Maximum epochs to defer settlement during an L2 gas spike (default: 12)",
    )
    parser.add_argument(
        "--interval-s",
        type=float,
        default=float(get_env("AMORTIA_SETTLER_INTERVAL_S", "120") or "120"),
        help="Polling interval in seconds (default: 120s matching 2-min L2 epochs)",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single poll/settle cycle and exit (for Kubernetes CronJobs)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Evaluate Guarded-DP stopping decisions without calling POST /admin/settle",
    )
    return parser


async def _run_loop(args: argparse.Namespace) -> None:
    daemon = EconSettlerDaemon(
        proxy_url=args.proxy_url,
        rpc_url=args.rpc_url,
        min_unsettled_wei=args.min_unsettled_wei,
        policy=GuardedL2StoppingPolicy(max_defer_epochs=args.max_defer_epochs),
        dry_run=args.dry_run,
    )
    while True:
        report = await daemon.step_once()
        print(json.dumps(report, sort_keys=True), flush=True)
        if args.once:
            break
        await asyncio.sleep(args.interval_s)


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    asyncio.run(_run_loop(args))


if __name__ == "__main__":
    main()
