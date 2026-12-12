"""Dynamic pricing engines shared by amortia.proxy and amortia.router."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class EIP1559Controller:
    """EIP-1559-style epoch congestion controller for an MCP/A2A provider."""

    base_fee: float
    target_utilization: float
    max_capacity: float
    step_delta: float = 0.125
    min_fee: float = 1e-6
    epoch: int = 0
    allow_unstable_delta: bool = False

    def __post_init__(self) -> None:
        if not (0.0 < self.target_utilization <= self.max_capacity):
            raise ValueError("target_utilization must lie in (0, max_capacity]")
        max_delta = 1.0 if self.allow_unstable_delta else 0.25
        if not (0.0 < self.step_delta <= max_delta):
            raise ValueError(f"step_delta must lie in (0, {max_delta}]")
        self.base_fee = max(self.base_fee, self.min_fee)

    def step_epoch(self, observed_utilization: float) -> float:
        """Advance one epoch and update the base fee from observed utilization."""
        clamped_u = max(0.0, min(observed_utilization, self.max_capacity))
        delta_ratio = (clamped_u - self.target_utilization) / self.target_utilization
        updated = self.base_fee * (1.0 + self.step_delta * delta_ratio)
        self.base_fee = max(self.min_fee, updated)
        self.epoch += 1
        return self.base_fee

    def quote_usd(self, token_usd_price: float = 1.0) -> float:
        """Return unit price in USD (set token_usd_price != 1.0 for volatile-token mode)."""
        return self.base_fee * token_usd_price


@dataclass
class VirtualAMMPool:
    """Constant-product virtual AMM bonding curve for scarce provider capacity slots.

    Maintains invariant V * R = k where R is remaining capacity in the current window
    and V is the virtual stablecoin reserve.
    """

    capacity_reserve: float
    virtual_usd_reserve: float
    initial_capacity: float | None = None

    def __post_init__(self) -> None:
        if self.capacity_reserve <= 0 or self.virtual_usd_reserve <= 0:
            raise ValueError("Reserves must be strictly positive")
        if self.initial_capacity is None:
            self.initial_capacity = self.capacity_reserve

    @property
    def invariant_k(self) -> float:
        return self.capacity_reserve * self.virtual_usd_reserve

    @property
    def marginal_price(self) -> float:
        """Instantaneous spot price V / R per unit capacity."""
        return self.virtual_usd_reserve / self.capacity_reserve

    def quote_cost(self, units: float, token_usd_price: float = 1.0) -> float:
        """Return exact USD cost to purchase `units` of capacity along V * R = k."""
        if units <= 0:
            raise ValueError("units must be positive")
        if units >= self.capacity_reserve:
            raise ValueError("Requested units exceed remaining capacity reserve")
        delta_v = (self.virtual_usd_reserve * units) / (self.capacity_reserve - units)
        return delta_v * token_usd_price

    def reserve_capacity(self, units: float, token_usd_price: float = 1.0) -> float:
        """Consume `units` of capacity and return charged USD cost."""
        cost_usd = self.quote_cost(units, token_usd_price=token_usd_price)
        delta_v = cost_usd / token_usd_price
        self.capacity_reserve -= units
        self.virtual_usd_reserve += delta_v
        return cost_usd

    def replenish(self, units: float) -> None:
        """Release completed capacity back into the pool along the constant-product curve."""
        if units <= 0:
            return
        max_r = self.initial_capacity or (self.capacity_reserve + units)
        new_r = min(max_r, self.capacity_reserve + units)
        self.virtual_usd_reserve = self.invariant_k / new_r
        self.capacity_reserve = new_r
