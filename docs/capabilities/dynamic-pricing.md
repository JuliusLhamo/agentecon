# Dynamic Pricing & Spend Firewall

Amortia replaces static API rate limits with two formal dynamic pricing controllers (`eip1559` and `amm`), paired with client-side hard budget ceilings and retry-storm circuit breakers.

---

## 1. EIP-1559 Utilization Controller (`pricing="eip1559"`)

Implemented in `amortia.core.pricing.EIP1559Controller`, the controller updates the per-unit base fee `p_t` at the end of each call epoch window (`epoch_calls_window`) based on observed utilization `u_t` relative to target utilization `u*`:

```text
p_{t+1} = max(min_fee,  p_t * (1 + delta * (u_t - u*) / u*))
```

### Stability Bound (`step_delta <= 0.25`)

By default, `EIP1559Controller` enforces `0 < step_delta <= 0.25` (default `step_delta = 0.125`, matching Ethereum's EIP-1559 elasticity). Aggressive step sizes (`delta > 0.25`) induce damped-to-chaotic price oscillations under bursty multi-agent traffic and are rejected unless `allow_unstable_delta=True` is explicitly passed for experiments.

| Parameter | CLI / Env Var | Default | Behavior |
| :--- | :--- | :--- | :--- |
| `base_fee` | `--base-fee-wei` / `AMORTIA_BASE_FEE_WEI` | `100000000000000` (`1e14`) | Initial unit price in wei (or USDC micro-units) |
| `max_capacity` | `--max-capacity` / `AMORTIA_MAX_CAPACITY` | `4.0` (CLI) / `8.0` (Helm) | Upper utilization cap per epoch |
| `target_utilization` | `max_capacity / 2` | `2.0` / `4.0` | Target load; above target raises price, below lowers price |
| `epoch_calls_window` | `--epoch-calls` / `AMORTIA_EPOCH_CALLS` | `4` | Paid calls before advancing the epoch |

---

## 2. Virtual-AMM Bonding Curve (`pricing="amm"`)

Implemented in `amortia.core.pricing.VirtualAMMPool`, this mode protects **hard-bounded resources** (such as GPU inference slots or isolated Kubernetes sandboxes) with a constant-product invariant:

```text
V * R = k
```

where `R` is remaining capacity slots in the window and `V` is the virtual reserve. Purchasing `u` units (`u < R`) costs:

```text
cost(u) = (V * u) / (R - u)
```

As remaining capacity `R -> u`, marginal price rises convexly toward infinity—acting as a continuous economic barrier that prevents saturation without dropping high-urgency requests. Completed slots replenish along the curve via `replenish(units)`.

---

## 3. Client Spend Firewall & Retry-Storm Circuit Breaker

`EconomicMCPClient` and `MultiProviderA2ARouter` enforce deterministic spend ceilings **locally before signing any `X-PAYMENT` voucher**:

- **Hard Session Budget (`budget_wei`):** Tracks `total_spent_wei` across all calls. If `total_spent_wei + max_call_cost > budget_wei`, the client raises `BudgetExceededError` without sending the request upstream.
- **Per-Call Unit Cap (`max_units_per_call`):** Bounds maximum pre-authorized spend per single tool invocation so a sudden price spike cannot drain the entire session budget in one call.
- **Retry-Storm Cutoff:** When a malformed tool argument or LLM hallucination triggers repeated retries, dynamic price escalation plus local circuit breaking halts runaway spend (**23.9x–31.2x** spend reduction compared to unprotected retry loops).

---

## 4. Urgency-Aware Multi-Provider A2A Routing

When orchestrating competing A2A specialist agents (e.g., a fast GPU tier vs. an economy batch tier), `MultiProviderA2ARouter` continuously discovers live `x-econ` quotes and minimizes total utility cost:

```text
score_i = quoted_cost_i + alpha_urgency * latency_i + gamma_risk * risk_i
```

- **High-urgency tasks** (`alpha_urgency_wei_per_s` high) route to low-latency providers even at higher spot prices.
- **Background / batch tasks** (`alpha_urgency_wei_per_s` low) automatically route to the lowest-cost economy provider.
- **Automatic Congestion Failover:** If the primary provider's EIP-1559 price spikes or returns HTTP `402` above tolerance, the router fails over seamlessly to the next verified specialist.
