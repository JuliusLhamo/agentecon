# Dynamic Pricing, Metering & Spend Firewall

Amortia separates pricing into two **orthogonal, composable axes**:

1. **Pricing Engine (`AMORTIA_PRICING`)** — *how the base unit price evolves* (`fixed`, `tiered`, `eip1559`, `amm`, `latency_pid`).
2. **Metering Schedule (`AMORTIA_METERING`)** — *what is measured per request* (`per_call`, `per_tool`, `token_asymmetric`, `cost_plus`, or `legacy_output`).

Any pricing engine composes cleanly with any metering schedule (e.g. `fixed` + `per_tool`, `tiered` + `per_call`, `latency_pid` + `token_asymmetric`, or `fixed` + `cost_plus`).

---

## Axis 1: Pricing Engines (`amortia.core.pricing`)

| Mode | Engine Class | Best For | Behavior |
| :--- | :--- | :--- | :--- |
| **`fixed`** | `FixedPricingEngine` | Predictable B2B APIs & internal FinOps budgets | Constant unit price (`base_fee`), zero congestion drift |
| **`tiered`** | `TieredPricingEngine` | Freemium MCP tools, volume discounts, or progressive surge brackets | Graduated call-count brackets (`per_client` or `global`), supports `0`-cost free tiers |
| **`eip1559`** | `EIP1559Controller` | Shared LLM/MCP endpoints with bursty traffic | Utilization-adaptive epoch fee adjustment with proven stability bound (`step_delta <= 0.25`) |
| **`amm`** | `VirtualAMMPool` | Hard-bounded GPU slots & sandbox containers | Convex constant-product bonding curve (`V * R = k`) preventing capacity saturation |
| **`latency_pid`** | `LatencyPIDController` | Heavy-tailed LLM / reasoning / RAG queues with strict p95 SLAs | Tail-latency PID feedback loop (`p95` vs `target_latency_ms`) with anti-windup & `±25%` step clamp |

### 1. Fixed Rate (`pricing="fixed"`)
Charges an exact constant `base_fee` across every epoch while preserving full W3C DID identity, spend caps, kill-switches, and signed SHA-256 receipts.

```bash
amortia-proxy --target http://127.0.0.1:8000 \
  --pricing fixed --metering per_call --base-fee-wei 2000
```

### 2. Tiered Brackets (`pricing="tiered"`)
Supports both **freemium + volume discounts** and **progressive anti-abuse surge tiers**, tracked per client wallet (`--tier-scope per_client`, default) or globally (`--tier-scope global`):

```bash
# First 100 calls FREE (0), calls 101–1,000 at 500, calls 1,001+ at 200
amortia-proxy --target http://127.0.0.1:8000 \
  --pricing tiered --tiers "100:0,1000:500,*:200" --tier-scope per_client
```

Free-tier (`0`-cost) calls still emit provider-signed SHA-256 `output_hash` receipts; as soon as a client crosses a bracket, `amortia-proxy` returns an updated HTTP `402` quote and `EconomicMCPClient` renegotiates automatically.

### 3. EIP-1559 Utilization Controller (`pricing="eip1559"`)
Updates the per-unit base fee `p_t` at the end of each call epoch window (`epoch_calls_window`) based on observed utilization `u_t` relative to target utilization `u*`:

```text
p_{t+1} = max(min_fee,  p_t * (1 + delta * (u_t - u*) / u*))
```

By default, `EIP1559Controller` enforces `0 < step_delta <= 0.25` (default `0.125`, matching Ethereum's EIP-1559 elasticity) to guarantee damped convergence without oscillatory chaos.

### 4. Virtual-AMM Bonding Curve (`pricing="amm"`)
Protects **hard-bounded resources** with a constant-product invariant `V * R = k` where `R` is remaining capacity slots and `V` is the virtual reserve:

```text
cost(u) = (V * u) / (R - u)
```

As remaining capacity `R -> u`, marginal price climbs convexly, acting as a continuous economic admission barrier. Completed slots replenish along the curve via `replenish(units)`.

### 5. Tail-Latency PID SLA Controller (`pricing="latency_pid"`)
Call-count `eip1559` treats a 20 ms cache lookup and a 10-second reasoning prompt identically. `LatencyPIDController` instead tracks a sliding window of upstream latencies, computes the live **p95 tail latency**, and regulates unit price to hold `p95 <= target_latency_ms`:

```text
e_t   = (p95_t - L*) / L*
u_t   = clip(Kp * e_t + Ki * I_t + Kd * (e_t - e_{t-1}), -0.25, +0.25)
p_{t+1} = clip(p_t * (1 + u_t), min_fee, max_fee)
```

```bash
amortia-proxy --target http://127.0.0.1:8000 \
  --pricing latency_pid --target-latency-ms 250 --metering token_asymmetric
```

---

## Axis 2: Metering Schedules (`amortia.core.metering`)

| Mode | CLI / Env Var | How Cost Is Calculated |
| :--- | :--- | :--- |
| **`per_call`** | `--metering per_call` | Exact `1.0` unit per call regardless of response size |
| **`per_tool`** | `--metering per_tool` | Distinct fixed price (`--tool-prices`) or weight multiplier (`--tool-multipliers`) per MCP tool / A2A skill |
| **`token_asymmetric`** | `--metering token_asymmetric` | Weighted `(uncached_in * 1.0 + cached_in * 0.25 + out * 4.0) / tokens_per_unit` from OpenAI / Anthropic / vLLM / MCP `usage` dicts (with deterministic fallback estimation) |
| **`cost_plus`** | `--metering cost_plus` | Upstream pass-through cost (`X-Upstream-Cost-Usd`, `X-Upstream-Cost-Wei`, JSON `cost_usd`, or built-in model token rate lookup) × `(1 + margin)` |
| **`legacy_output`** *(default)* | `--metering legacy_output` | 10-output-token blocks (`max(1, output_tokens // 10)`) |

### Composing Per-Tool, Asymmetric Tokens & Cost-Plus Margin

```python
from amortia import wrap_asgi_app

# Example A: Per-tool fixed price schedule for heterogeneous MCP tools
app = wrap_asgi_app(
    my_mcp_app,
    pricing_mode="fixed",
    metering_mode="per_tool",
    initial_unit_price_wei=1_000,
    tool_fixed_prices={"search_docs": 500, "run_sql": 4_000, "deep_audit": 15_000},
)

# Example B: Tail-latency PID SLA controller + 4x output-weighted token billing
llm_app = wrap_asgi_app(
    my_rag_mcp_app,
    pricing_mode="latency_pid",
    target_latency_ms=250.0,
    metering_mode="token_asymmetric",
    input_token_weight=1.0,
    output_token_weight=4.0,
    cached_token_weight=0.25,
    tokens_per_unit=1000,
)

# Example C: Upstream LLM/API pass-through + 20% margin in USDC micro-units
wrapper_app = wrap_asgi_app(
    my_orchestrator_app,
    pricing_mode="fixed",
    metering_mode="cost_plus",
    cost_plus_margin=0.20,       # +20% markup on X-Upstream-Cost-Usd or model usage
    usd_to_wei_rate=1_000_000.0, # 6-decimal Base USDC micro-units
    cost_plus_floor_wei=500,     # $0.0005 minimum gateway floor
)
```

---

## Client Spend Firewall & Urgency-Aware A2A Routing

`EconomicMCPClient` and `MultiProviderA2ARouter` enforce deterministic spend ceilings **locally before signing any `X-PAYMENT` voucher**:

- **Hard Session Budget (`budget_wei`):** Tracks `total_spent_wei` across all calls and raises `BudgetExceededError` before forwarding if `total_spent_wei + max_call_cost > budget_wei`.
- **Per-Call Unit Cap (`max_units_per_call`):** Bounds maximum pre-authorized spend per single invocation so a price spike cannot drain a session in one call.
- **Retry-Storm Cutoff:** Dynamic price escalation plus local circuit breaking cuts runaway retry spend by **23.9x–31.2x**.
- **Urgency-Aware A2A Routing:** `MultiProviderA2ARouter` scores verified `x-econ` candidates via `score_i = quoted_cost_i + alpha_urgency * latency_i + gamma_risk * risk_i`, sending urgent tasks to low-latency tiers and background jobs to economy tiers with automatic `402` failover.
