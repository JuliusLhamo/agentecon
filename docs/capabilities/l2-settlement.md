# Layer-2 Batch Settlement & `amortia-settler`

Settling individual sub-cent agent calls directly on-chain does not scale. Amortia keeps all per-call execution off-chain in **cumulative EIP-712 payment channels** and amortizes settlement into periodic Base Layer-2 batch transactions.

---

## Cumulative Payment Channels

For each `(client, provider, channelId)` tuple, the client signs monotonically increasing `cumulativeAuthorized` vouchers off-chain:

- Call 1: `cumulativeAuthorized = 100`, `nonce = 1`
- Call 2: `cumulativeAuthorized = 225`, `nonce = 2`
- Call 100: `cumulativeAuthorized = 14,800`, `nonce = 100`

Because each new voucher supersedes all earlier nonces on that channel, `amortia-proxy` only needs to store and submit **one latest voucher per active client channel** when calling `POST /admin/settle`.

- **Measured L2 compression:** **1,130x** gas compression (**78.8 L2 gas/call** batched across multi-channel Base Sepolia settlement).
- **Pull-Over-Push Accounting:** `settleBatch()` and `settleBatchToken()` never push ETH or ERC-20 transfers inside the loop. They credit `providerBalance[provider]` / `tokenProviderBalance[token][provider]` in storage, eliminating DoS/griefing vectors. Providers withdraw accrued revenue in **O(1)** gas via `claimAllRevenue()` (37,478 gas) or `claimAllTokenRevenue(token)`.

---

## Native ETH & ERC-20 USDC Support

`EscrowBatchSettlement.sol` supports two parallel settlement rails in a single audited contract:

| Rail | Voucher Type | Escrow Functions | Batch Settlement | Provider Claim |
| :--- | :--- | :--- | :--- | :--- |
| **Native ETH** | `CumulativeVoucher` | `deposit()`, `withdraw(amount)` | `settleBatch(vouchers, sigs)` | `claimAllRevenue()` |
| **ERC-20 USDC** | `TokenCumulativeVoucher` | `depositToken(token, amount)`, `withdrawToken(token, amount)` | `settleBatchToken(vouchers, sigs)` | `claimAllTokenRevenue(token)` |

Enable USDC settlement on `amortia-proxy` via `ECON_SETTLEMENT_TOKEN` (or `--settlement-token`):

```bash
# Base Mainnet Circle USDC
export ECON_SETTLEMENT_TOKEN="0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"

# Base Sepolia Circle USDC
export ECON_SETTLEMENT_TOKEN="0x036CbD53842c5426634e7929541eC2318f3dCF7e"
```

---

## Autonomous Settlement with `amortia-settler`

Instead of flushing on a blind fixed timer (which may settle right into an L2 base-fee spike), run **`amortia-settler`** (`econ_proxy.settler`).

`amortia-settler` polls `/econ/status` alongside live Base L2 `baseFeePerGas` (`eth_getBlockByNumber("latest")`) and runs a strictly causal **Guarded L2 Optimal Stopping** policy (`GuardedL2StoppingPolicy`):

```mermaid
flowchart TD
    Poll["Poll /econ/status & L2 baseFeePerGas"] --> Check{"unsettled_wei >= min_unsettled_wei?"}
    Check -- No --> Idle["Observe gas & stay idle"]
    Check -- Yes --> Age{"deferral_age >= max_defer_epochs?"}
    Age -- Yes --> Settle["POST /admin/settle (deadline)"]
    Age -- No --> CV{"Trailing CV < 0.12 (flat regime)?"}
    CV -- Yes --> Settle2["POST /admin/settle (flat_fee_cv_gate)"]
    CV -- No --> Guard{"OOD > 1.25 * Q95 or Page-CUSUM >= 4.0?"}
    Guard -- Yes --> Settle3["POST /admin/settle (ood_cusum_guard)"]
    Guard -- No --> DP{"gas <= Markov DP reservation G*(t)?"}
    DP -- Yes --> Settle4["POST /admin/settle (below_reservation_threshold)"]
    DP -- No --> Defer["Defer settlement (increment deferral_age)"]
```

### Policy Safeguards

1. **Flat-Fee Volatility Gate (`CV < 0.12`):** During calm Base L2 periods where fees are flat, settles immediately with zero unnecessary deferral delay.
2. **OOD Upper-Quantile & Page-CUSUM Guard:** Detects sustained upward L2 gas regime shifts (`val > 1.25 * Q95` or upward Page-CUSUM `>= 4.0`) and flushes early to prevent breakout tail regret.
3. **Expanding-Window Markov Bellman DP:** Estimates a Laplace-smoothed empirical transition matrix over observed L2 gas quantiles and computes the finite-horizon reservation price `G*(t)` via backward induction.
4. **Hard Deadline (`--max-defer-epochs`):** Guarantees settlement always flushes within a bounded window (default: 12 epochs).

### Running `amortia-settler`

```bash
# Continuous background daemon (polls every 120s)
amortia-settler \
  --proxy-url http://127.0.0.1:8080 \
  --rpc-url https://sepolia.base.org \
  --min-unsettled-wei 100000000000000 \
  --max-defer-epochs 12 \
  --interval-s 120

# Single evaluation pass (for Kubernetes CronJobs or CI dry runs)
amortia-settler --proxy-url http://econ-proxy:8080 --rpc-url https://sepolia.base.org --once --dry-run
```
