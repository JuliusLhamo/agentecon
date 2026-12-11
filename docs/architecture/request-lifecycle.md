# 8-Step Request & Settlement Lifecycle

This page traces the exact wire protocol between an `econ_router` client, an `amortia-proxy` sidecar, an unmodified upstream MCP/A2A server, and the Base Layer-2 settlement contract.

---

## Sequence Diagram

```text
Client (econ_router)              Sidecar (amortia-proxy)          Upstream (:8000)       Base L2
        │                                    │                            │                  │
        │ 1. GET /.well-known/did.json       │                            │                  │
        │    GET /.well-known/agent.json     │                            │                  │
        ├───────────────────────────────────▶│                            │                  │
        │ 2. [Optional] eth_call agents(id)  │                            │                  │
        ├────────────────────────────────────┼────────────────────────────┼─────────────────▶│
        │ 3. POST /mcp or /a2a (no payment)  │                            │                  │
        ├───────────────────────────────────▶│                            │                  │
        │ 4. HTTP 402 Quote (price, DID, L2) │                            │                  │
        │◀───────────────────────────────────┤                            │                  │
        │ 5. Budget cap -> Sign EIP-712      │                            │                  │
        │    POST + X-PAYMENT                │                            │                  │
        ├───────────────────────────────────▶│ 6. Forward unmodified call │                  │
        │                                    ├───────────────────────────▶│                  │
        │                                    │    JSON-RPC or SSE stream  │                  │
        │ 7. HTTP 200 + X-PAYMENT-RESPONSE   │◀───────────────────────────┤                  │
        │◀───────────────────────────────────┤                            │                  │
        │    Verify SHA-256 -> Audit JSONL   │ 8. [Async] settleBatch() / settleBatchToken() │
        │                                    ├────────────────────────────┼─────────────────▶│
```

---

## Step-by-Step Wire Details

### 1. Discovery & Identity Verification
- The client fetches `GET /.well-known/did.json` (W3C DID Core v1.0) and, for A2A fleets, `GET /.well-known/agent.json`.
- `amortia-proxy` proxies the upstream Agent Card and injects an `x-econ` block containing live `unit_price_wei`, `pricing_mode`, `settlement_contract`, `settlement_token`, `agent_did`, and `sla_contract`.
- If `require_verified_identity=True` is enabled on the client, `ERC8004IdentityResolver` confirms the DID's `agentId` is owned on-chain by the provider's EVM address (`ownerOf(agentId)`).

### 2. Free Passthrough vs. HTTP `402` Challenge
- Discovery methods (`initialize`, `ping`, `tools/list`, `resources/list`, `prompts/list`) are forwarded directly with HTTP `200 OK`.
- Metered calls (`tools/call`, `tasks/send`, `message/send`, `message/stream`) without a valid `X-PAYMENT` header receive **HTTP `402 Payment Required`** containing a fresh pricing quote:
  - `provider`, `chain_id`, `settlement_contract`, `settlement_token` (`"native"` or ERC-20 address)
  - `unit_price_wei`, `pricing_mode`, `epoch`, `agent_did`, `sla_contract`

### 3. Local Budget Cap & Urgency Routing
- Before signing any voucher, `EconomicMCPClient` checks whether `total_spent_wei + max_call_cost <= budget_wei`. If not, it raises `BudgetExceededError` locally—**zero upstream traffic is sent**.
- In multi-provider A2A fleets, `MultiProviderA2ARouter` scores each candidate provider by:

```text
score(provider) = quoted_cost + alpha_urgency_wei_per_s * estimated_latency_s + gamma_risk_wei * risk_factor
```

- Providers below `min_stake_wei` or failing DID verification are filtered out prior to routing.

### 4. EIP-712 Cumulative Voucher Signing
- Instead of paying per call on-chain, the client increments its running channel counter (`cumulativeAuthorized += maxCallCost`, `nonce += 1`) and signs an EIP-712 typed struct (`CumulativeVoucher` for ETH or `TokenCumulativeVoucher` for ERC-20 USDC) bound to `(chainId, verifyingContract)`.
- The signed voucher is attached in the `X-PAYMENT` HTTP header.

### 5. Sidecar Verification & Upstream Execution
- `amortia-proxy` verifies the EIP-712 signer recovery, checks strict `nonce` monotonicity and `expiry`, confirms `cumulativeAuthorized - cumulativeMetered >= quoted_call_ceiling`, and forwards the unmodified request body to the upstream server over `127.0.0.1` or the internal Docker bridge.
- If the quote became stale because an EIP-1559 epoch rolled over, `amortia-proxy` returns a fresh `402` quote and `econ_router` automatically re-quotes and retries once.

### 6. Metering, Pricing Update & Durable Persistence
- For standard JSON responses, `amortia-proxy` computes metered units from output payload/token count.
- For **Server-Sent Events (`text/event-stream`)**, `amortia-proxy` streams chunks to the client in real time while counting SSE tokens/events and finalizing metered usage upon stream close.
- The updated channel state and latest signed voucher are persisted atomically to the configured `VoucherStore` (`sqlite://`, `postgresql://`, or `memory://`).
- The EIP-1559 or Virtual-AMM pricing engine updates for the next call/epoch.

### 7. Signed Receipt (`X-PAYMENT-RESPONSE`) & Audit Append
- `amortia-proxy` computes `output_hash = sha256(canonical_response_bytes)` and signs an EIP-191 metered receipt attached in the `X-PAYMENT-RESPONSE` header (plus `X-SLA-COMMITMENT` when `sla_contract` is configured).
- `econ_router` verifies the provider's signature and recomputes `SHA-256` over the received body. Any tamper or mismatch raises `ReceiptVerificationError`.
- The verified record is appended to the hash-chained JSONL audit ledger (`prev_record_hash` → `record_hash`).

### 8. Asynchronous L2 Batch Settlement
- On a schedule (Kubernetes `CronJob`, `amortia-settler` Guarded-DP daemon, or manual `POST /admin/settle`), `amortia-proxy` collects the **latest cumulative voucher per active channel** and submits a single `settleBatch()` (ETH) or `settleBatchToken()` (USDC) transaction to `EscrowBatchSettlement` on Base L2.
- The contract verifies all EIP-712 signatures, debits each client's escrow by the exact incremental delta (`cumulativeAuthorized - settledAmount`), and credits `providerBalance` via **Pull-Over-Push** (zero external ETH/token transfers inside the batch loop).
