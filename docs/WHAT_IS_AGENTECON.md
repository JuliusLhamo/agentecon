# What is AgentEcon (`a2a-mcp-econ`)?

**AgentEcon** (`a2a-mcp-econ`) is an open, non-invasive **economic coordination, decentralized identity, and cryptographic audit overlay** for AI agent networks built on the **Model Context Protocol (MCP)** and the **Agent-to-Agent (A2A)** protocol.

While MCP connects models to tools and A2A gives autonomous agents a shared communication language, neither protocol defines how independent agents across organizational boundaries establish **verifiable identity**, **price scarce compute dynamically under congestion**, **settle micro-payments economically on Layer-2**, or **prove what was delivered and billed**.

AgentEcon fills that missing economic layer without changing a single line of upstream client or server code. It consists of three coordinated components—plus a standalone verification CLI:

1. **`econ_router` (Client-Side Economic Router SDK):** Wraps any MCP client or A2A orchestrator to verify provider identities (`did:erc8004`), route tasks across competing specialists by latency urgency and live price, sign off-chain EIP-712 payment vouchers under a hard budget circuit breaker, and audit every returned receipt.
2. **`econ_proxy` (Provider-Side Dynamic Pricing Sidecar):** Wraps any unmodified MCP server, A2A specialist agent, or LLM inference engine to publish W3C DID documents (`/.well-known/did.json`), quote live congestion-responsive prices (EIP-1559 or Virtual AMM), verify and meter vouchers in memory, sign cryptographic SHA-256 delivery receipts, and emit OpenTelemetry/MLflow 3 traces.
3. **Base Layer-2 Anchor (Pure-L2 Smart Contracts):** Three verified Solidity smart contracts running exclusively on low-fee EVM Layer-2 rollups (Base Sepolia / OP-Stack; **zero Ethereum L1 settlement**): `MockERC8004Registry` for identity ownership, `EscrowBatchSettlement` for amortized multi-channel batch settlement (`1,130×` L2 gas compression) and $O(1)$ Pull-Over-Push payouts, and optional `StakeSlashingAdapter` for objective SLA enforcement.
4. **`econ-audit` (Cryptographic Audit CLI):** Verifies hash-chained client JSONL ledgers offline—or against live Base L2 RPC—detecting even a single-wei price alteration or single-byte payload modification.

> **Intuition (Decentralized Energy Grids → Open AI Markets):** Just as peer-to-peer energy platforms such as *Power Ledger* turned distributed rooftop solar into verifiable, dynamically priced, auditable grid supply, AgentEcon turns heterogeneous MCP tools and A2A specialist agents into verifiable, dynamically priced, auditable economic commodities.

---

## Why Use AgentEcon?

MCP and A2A solve *how* agents talk. AgentEcon solves *why* independent organizations can safely **pay, route, trust, and audit** each other in an open market.

### Problems That AgentEcon Solves

Consider an open market where autonomous trading, research, or enterprise agents hire external specialized agents (for example, a low-latency GPU DeFi Risk Auditor, an Economy Compliance Summarizer, and a real-time On-Chain Data MCP Server). With MCP and A2A alone—or with naive per-call crypto payments—six operational failures emerge immediately:

- **Identity Spoofing & Unverifiable Endpoints:** Anyone can host a `/.well-known/agent.json` file claiming to be a trusted specialist. Without cryptographic binding to an on-chain identity owner and collateral stake, clients cannot distinguish legitimate specialists from spoofed or faulty endpoints.
- **Unpriced FIFO Congestion & Starvation:** When traffic surges, unpriced queues treat a time-critical liquidation risk check identically to a background batch scraper. Urgent agents stall behind low-value traffic, depressing overall social welfare efficiency to ~76%.
- **Runaway LLM Retry Storms:** Autonomous LLM agents caught in malformed-argument or retry loops can burn unlimited API spend in seconds unless gated by deterministic, client-side cryptographic budget circuit breakers.
- **Prohibitive Per-Call Settlement Gas (Even on L2):** Settling each sub-cent AI tool call individually on Ethereum L1 is economically impossible—and even on Base Mainnet L2, unbatched per-call `x402` ($K=1$, `89,132` L2 gas/call) collapses welfare efficiency to **33.7%** during real L2 congestion surges (e.g., March 26, 2024 at `29.50` gwei L2).
- **Volatile-Token Bank Runs & Provider Insolvency:** Denominating off-chain payment channels in volatile altcoins exposes clients to vertical price spikes (*agentic bank runs*, up to 52.7% exhaustion on `PEPE/WETH`) and providers to catastrophic settlement haircuts (up to −98.9% on `WLUNA/WETH`).
- **Opaque, Unauditable Billing & Delivery:** Standard HTTP responses provide no non-repudiable cryptographic link tying *who* answered (DID), *what* they returned (`SHA-256`), *what* they billed (`actual_cost_wei`), and *which* on-chain L2 transaction settled the channel.

AgentEcon eliminates all six failures at the HTTP middleware boundary while preserving 100% compatibility with existing MCP and A2A software.

---

## AgentEcon Example Scenario

This scenario illustrates how **AgentEcon** coordinates heterogeneous agents during a live market congestion spike.

### A User's Urgent Request

A treasury manager asks an autonomous **Orchestrator Agent** to run an immediate collateral health-factor audit across multiple DeFi pools during a market volatility wave, while background portfolio indexers simultaneously issue dozens of low-urgency batch queries.

### The Available Specialists

Three external A2A/MCP providers advertise the `liquidation_risk` skill on the open network:

- **Fast-Premium Specialist** (`50 ms` base latency, staked, verified `did:erc8004:...1`)
- **Economy Specialist** (`200 ms` base latency, staked, verified `did:erc8004:...2`)
- **Unstaked Impersonator** (advertises ultra-low price, `0` collateral stake, spoofed/unverified owner)

### The Economic Coordination Challenge (Without AgentEcon)

With A2A/MCP alone:
1. Background scrapers flood the Fast-Premium specialist alongside urgent liquidation monitors, causing tail latency to spike.
2. Nothing stops the orchestrator from routing to the unstaked impersonator.
3. If an LLM enters a retry loop, there is no cryptographic spend cap.
4. Settling every tool call individually on-chain costs more in gas than the inference call itself during L2 bursts.
5. After execution, there is no tamper-evident receipt proving which provider returned which JSON payload at what price.

### The "With AgentEcon" Solution

```mermaid
flowchart LR
    C["Client Agent<br/>(Unmodified)"] <--> R["econ_router<br/>1. Verify did:erc8004<br/>2. Urgency-aware route<br/>3. Sign EIP-712 + cap<br/>4. Audit JSONL"]
    R -- "MCP / A2A + X-PAYMENT" --> P1["econ_proxy (Fast)<br/>EIP-1559 / vAMM<br/>Verify + Meter + Receipt"]
    R -. "Low-Urgency Route" .-> P2["econ_proxy (Economy)<br/>Lower Dynamic Quote"]
    P1 <--> S1["Fast Specialist<br/>(Unmodified)"]
    P2 <--> S2["Economy Specialist<br/>(Unmodified)"]
    R <-. "DID Check & econ-audit" .-> L2["Base Layer-2 Anchor<br/>ERC-8004 + EscrowBatchSettlement + SLA"]
    P1 -. "Async settleBatch()<br/>(Guarded L2 DP)" .-> L2
    P2 -. "Async settleBatch()" .-> L2
```

With **AgentEcon**:
1. **`econ_router`** fetches `/.well-known/did.json` and `/.well-known/agent.json`, rejects the unstaked/spoofed impersonator automatically, and computes each verified provider's disutility $J_{ij} = \alpha_i L_j + p_j + \gamma_i r_j$.
2. As demand surges, **`econ_proxy`** raises Fast-Premium's EIP-1559 quote smoothly; high-urgency liquidation checks pay the premium for `50 ms` execution, while low-urgency indexers automatically shift to the Economy specialist (**95.6% oracle welfare efficiency** vs. 76.3% FIFO).
3. Every call runs **0-RTT off-chain** using monotonic EIP-712 cumulative vouchers under a strict local `budget_cap_wei` (**23.9×–31.2×** runaway retry-storm spend reduction).
4. **`econ_proxy`** signs a `SHA-256` `X-PAYMENT-RESPONSE` receipt and emits an OpenTelemetry/MLflow 3 trace; **`econ_router`** verifies the signature and appends a hash-chained record to the JSONL audit ledger (`econ-audit verify` → `PASS`).
5. Asynchronously, **`econ_proxy`** flushes only the *latest* cumulative voucher per channel via `settleBatch()` on **Base L2** using strictly causal Guarded Optimal Stopping (**1,130×** L2 gas reduction to `78.8` L2 gas/call).

---

## Core Benefits of AgentEcon

- **Zero Upstream Code Modification:** Drop `econ_proxy` in front of any existing MCP server, A2A agent, or vLLM endpoint and wrap client calls with `econ_router`. Upstream application code stays untouched.
- **Verifiable Decentralized Identity:** Every provider is bound to a portable W3C DID (`did:erc8004:<chainId>:<registry>:<agentId>`) anchored to an on-chain ERC-8004 owner and verifiable collateral stake.
- **Incentive-Compatible Congestion Allocation:** EIP-1559 utilization pricing ($\delta\eta < 2$) and Virtual-AMM capacity curves ($x \cdot y = k$) separate urgent from deferrable workloads automatically, sustaining **95.6%** of omniscient oracle welfare.
- **Pure Layer-2 Economic Viability:** Off-chain EIP-712 cumulative vouchers + multi-channel `settleBatch()` compress Base L2 execution gas by **1,130×** (`78.8` L2 gas/call, `0.493` nETH/call at $C=15, K=500$) with $O(1)$ Pull-Over-Push revenue claims (`37,478` gas) and strictly causal L2 gas deferral (+6.14% to +13.39% savings on real Base Mainnet blocks).
- **End-to-End Cryptographic Auditability:** Every response is cryptographically bound to `did → task_hash → voucher → SHA-256(output) → l2_tx_hash` in a hash-chained JSONL ledger (`econ-audit`) correlated with W3C `traceparent` / MLflow 3 GenAI traces.
- **Deterministic Budget Safety:** Client-side budget caps halt runaway LLM retry loops before funds leave escrow, and stablecoin-denominated channels prevent two-sided currency insolvency.

---

## Key Design Principles

1. **Zero-Modification Interoperability:** Rides strictly inside standard HTTP headers (`402`, `X-PAYMENT`, `X-PAYMENT-RESPONSE`, `X-SLA-COMMITMENT`, `traceparent`) and non-breaking `/.well-known/` JSON extensions (`did.json` and `agent.json` `"x-econ"`).
2. **Pure Layer-2 Settlement (No L1 Dependency):** Designed exclusively for low-fee EVM Layer-2 rollups (Base / OP-Stack). Ethereum L1 settlement is explicitly excluded as structurally incompatible with sub-cent AI micro-tasks.
3. **Zero-Drift Economic Core:** The exact `EIP1559Controller` and `VirtualAMMPool` implementations in `econ_core` run verbatim in both the live FastAPI sidecar and the 1,000-agent empirical simulator, eliminating model-to-production drift.
4. **Cryptographic Verifiability Over Blind Trust:** Clients never trust a server's self-reported identity or billing totals—every DID owner, voucher delta, response `SHA-256` hash, and ledger chain hash is cryptographically verified.
5. **Opaque Upstream Execution:** Mirrors A2A's opacity principle—providers keep their models, prompts, weights, and internal tools private while exposing standardized economic quotes, verifiable receipts, and objective JSON-schema SLAs.

---

## Understanding the Agent Stack: Models, Frameworks, MCP, A2A, and AgentEcon

Each layer of the modern open agent stack answers a distinct architectural question:

| Layer | Examples | Question It Answers |
|---|---|---|
| **Models** | Qwen2.5, Llama-3.2, Mistral, Gemini, Claude | *How does the agent reason and generate outputs?* |
| **Agent Frameworks** | LangGraph, CrewAI, Google ADK, AutoGen | *How do developers orchestrate prompts, memory, and control flow?* |
| **Tool Context (MCP)** | Model Context Protocol (`tools/call`) | *How does one agent connect to external data, APIs, and tools?* |
| **Agent Messaging (A2A)** | Agent2Agent (`agent.json`, `tasks/send`) | *How do autonomous agents discover and collaborate across organizations?* |
| **Economic & Audit Overlay (AgentEcon)** | **`econ_router` + `econ_proxy` + Base L2 Anchor** | ***How do open agents verify identity, price scarce compute, settle micro-payments on L2, and audit every call?*** |

### AgentEcon with MCP vs. A2A

AgentEcon is transport-agnostic across both standards:

- **With MCP (`tools/call`):** `econ_proxy` wraps any stateless or stateful MCP HTTP/JSON-RPC tool server (e.g., GPU RAG search, ClickHouse query API). `econ_router` attaches `X-PAYMENT` headers to JSON-RPC `tools/call` requests, verifies `X-PAYMENT-RESPONSE` receipts, and bills strictly by metered execution units or tokens.
- **With A2A (`/.well-known/agent.json`, `tasks/send`):** `econ_proxy` enriches the A2A Agent Card with live `"x-econ"` quotes and serves `/.well-known/did.json`. `econ_router` discovers multiple competing specialist agents, filters spoofed DIDs, routes each task to the minimum-disutility specialist, and fails over mid-flight if a specialist congests or degrades.

### AgentEcon and Agent Frameworks

Because `econ_router` is a lightweight Python HTTP client wrapper and `econ_proxy` is a standalone FastAPI/Docker/Kubernetes sidecar, AgentEcon works identically with **LangGraph**, **CrewAI**, **Google ADK**, **vLLM (`vllm-metal`)**, or custom Python/HTTP clients without locking you into any single framework.

---

## The AgentEcon Request Lifecycle

Every interaction follows **five stages**—with **zero on-chain transactions on the critical request path**:

### Stage 1: Decentralized Identity & Quote Discovery

The client fetches each provider's W3C DID document and enriched Agent Card, then verifies on-chain ERC-8004 ownership and collateral stake before considering the provider eligible.

```mermaid
sequenceDiagram
    participant C as Client + econ_router
    participant P as econ_proxy
    participant L2 as Base L2 (ERC-8004)
    C->>P: GET /.well-known/did.json
    P-->>C: W3C DID Document (did:erc8004:84532:0x502D...:1)
    C->>P: GET /.well-known/agent.json
    P-->>C: A2A Agent Card + "x-econ" (price, utilization, stake, agent_did)
    C->>L2: ownerOf(agentId) [cached]
    L2-->>C: Verified provider EVM address
```

### Stage 2: Cold HTTP `402` Price Challenge & Urgency Routing

If the client does not yet hold a cached quote, an unauthenticated call returns HTTP `402 Payment Required` carrying live EIP-1559 or Virtual-AMM pricing terms. `econ_router` selects the verified provider minimizing $J_{ij} = \alpha_i L_j + p_j + \gamma_i r_j$.

### Stage 3: 0-RTT Warm Paid Execution & Post-Execution Metering

For every call, `econ_router` checks its local `budget_cap_wei`, signs a monotonic off-chain EIP-712 `CumulativeVoucher`, and forwards the unmodified MCP/A2A payload. `econ_proxy` verifies the voucher in memory, proxies to the unmodified server, meters actual tokens/units, and returns a signed `SHA-256` receipt.

```mermaid
sequenceDiagram
    participant R as econ_router (Client SDK)
    participant P as econ_proxy (Sidecar)
    participant S as Unmodified MCP / A2A Server
    R->>P: POST /a2a or /mcp + X-PAYMENT (EIP-712 Voucher) + traceparent
    P->>P: Verify ECDSA signer, monotonic nonce, escrow ceiling
    P->>S: Unmodified JSON-RPC request
    S-->>P: Unmodified JSON-RPC response
    P->>P: Meter actual cost <= maxCallCost; compute SHA-256(body)
    P-->>R: 200 OK + X-PAYMENT-RESPONSE (signed output_hash, actual_cost)
```

### Stage 4: Client-Side Receipt Verification & Audit Logging

Immediately on receiving `200 OK`, `econ_router` verifies:
1. Provider EIP-191 receipt signature matches the ERC-8004 verified owner.
2. `SHA-256(response_body) == receipt.output_hash`.
3. `receipt.actual_cost_wei <= voucher.max_call_cost_wei`.
4. Appends a hash-chained record (`prev_hash → record_hash`) to the local JSONL `AuditLedger` (independently verifiable via `econ-audit verify`).

### Stage 5: Asynchronous Batched Base L2 Settlement & Optional SLA Enforcement

Periodically—triggered by channel depth $K$ or our strictly causal **Volatility-Gated Expanding-Window OOD + Page-CUSUM Optimal Stopping** controller—`econ_proxy` submits only the *latest* cumulative voucher per channel in a single Base L2 transaction.

```mermaid
sequenceDiagram
    participant P as econ_proxy (Batch Settler)
    participant L2 as Base L2 (EscrowBatchSettlement)
    participant SLA as StakeSlashingAdapter (Optional)
    P->>L2: settleBatch(vouchers[1..C], actuals, sigs) [1 L2 tx for C*K calls]
    L2-->>P: Credits providerBalance (Pull-Over-Push, 0 external transfers)
    P->>L2: claimAllRevenue() [O(1) constant 37,478 L2 gas]
    Note over P,SLA: Optional objective breach path (SchemaMismatch / Timeout)
    P-->>SLA: openSLAChallenge() -> refute() or finalizeSlash() (50/50 comp/burn, -100 rep)
```

---

## Core Concepts and Components

### Core Actors in AgentEcon Interactions

- **User / Principal:** The human operator, organization, or automated treasury service that sets task goals, urgency preference $\alpha_i$, and a hard spend ceiling (`budget_cap_wei`).
- **Client Agent (Unmodified):** Any MCP client or A2A orchestrator (e.g., Claude, LangGraph, local vLLM agent) generating tool or specialist requests.
- **`econ_router` (Client-Side Economic Router SDK):** The client overlay (`packages/econ_router/`) performing DID verification, congestion-game provider selection, EIP-712 voucher signing, budget circuit breaking, and receipt auditing.
- **`econ_proxy` (Provider-Side Dynamic Pricing Sidecar):** The provider reverse-proxy (`packages/econ_proxy/`) publishing DID/Agent Cards, running EIP-1559 or Virtual-AMM fee controllers, verifying vouchers, metering responses, signing receipts, and exporting OpenTelemetry spans.
- **Specialist / Tool Server (Unmodified):** The backend MCP tool server, A2A specialist agent, or GPU LLM serving engine whose code remains completely opaque and untouched.
- **Base Layer-2 Anchor:** The on-chain EVM Layer-2 smart contract suite (`contracts/src/`) holding client escrow, ERC-8004 agent identity registrations, batch settlement logic, and optional SLA collateral.
- **Auditor (`econ-audit`):** Any operator, regulator, or automated verifier inspecting the hash-chained JSONL audit ledger offline or against a Base L2 RPC endpoint (`packages/econ_core/audit.py`).

### Fundamental Protocol & Economic Elements

| Element | Description | Key Purpose |
|---|---|---|
| **W3C DID Document** (`/.well-known/did.json`) | Standard W3C DID Core v1.0 JSON binding `did:erc8004:<chainId>:<registry>:<agentId>` to an EVM controller key and service endpoints. | Gives every agent a portable, cryptographically verifiable decentralized identity across trust boundaries. |
| **Enriched Agent Card** (`/.well-known/agent.json`) | Standard A2A Agent Card augmented with a non-breaking `"x-econ"` extension block (live price, utilization, latency, stake, `agent_did`). | Enables simultaneous capability discovery, identity checks, and real-time economic price comparison. |
| **Dynamic Quote** (`EIP-1559` / `Virtual AMM`) | Congestion-responsive unit price updated across epochs (EIP-1559, $\delta\eta < 2$) or continuously within an epoch (Virtual CFMM $x \cdot y = k$). | Separates urgent from deferrable workloads and prevents FIFO queue collapse during bursts. |
| **Cumulative Voucher** (`X-PAYMENT`) | Off-chain EIP-712 typed signature committing to `(channelId, nonce, cumulativeAmount, maxCallCost, expiry)`. | Allows thousands of 0-RTT calls with zero per-call gas; only the single highest-nonce voucher ever touches Base L2. |
| **Signed Metered Receipt** (`X-PAYMENT-RESPONSE`) | Provider EIP-191 signature over `(channelId, nonce, actualCostWei, output_hash, timestamp)`. | Proves non-repudiably what payload (`SHA-256`) was delivered and exact metered cost billed. |
| **Audit Ledger Record** (`AuditLedger` JSONL) | Hash-chained JSONL entry (`prev_hash → record_hash`) linking `did → task_hash → voucher → receipt → l2_tx_hash`. | Provides tamper-evident, end-to-end financial and execution traceability verifiable via `econ-audit verify`. |
| **SLA Commitment** (`X-SLA-COMMITMENT`) | Optional provider-signed commitment to latency deadline and expected JSON schema hash. | Enables objective, closed-loop optimistic `SchemaMismatch` slashing on Base L2 without zkML. |
| **L2 Batch Settlement** (`settleBatch`) | Single atomic Base L2 transaction settling $C$ channels covering $K$ calls each via Pull-Over-Push accounting. | Amortizes L2 settlement gas by `1,130×` (`78.8` L2 gas/call) with DoS-immune $O(1)$ claims. |

### Interaction Mechanisms

AgentEcon supports five complementary interaction patterns layered cleanly over HTTP(S) and Base L2:

1. **Cold `402` Price Handshake:** First-contact discovery where an unpaid call returns HTTP `402` with live `"x-econ"` terms and settlement domain metadata.
2. **0-RTT Pre-Signed Warm Path:** Steady-state invocation where `econ_router` attaches a fresh monotonic EIP-712 `X-PAYMENT` voucher directly on the request, adding `< 0.5%` latency overhead on 14B+ LLMs (`r(P) = 21.0 · P^{-1.25}`).
3. **Multi-Provider Urgency Routing & Mid-Flight Failover:** Continuous re-evaluation of live quotes across verified providers, automatically diverting traffic when a specialist's utilization or price spikes (100% live failover across 84/84 waves).
4. **Asynchronous Guarded L2 Batching:** Background settlement scheduled by channel depth $K$ or causal volatility-gated expanding-window OOD + Page-CUSUM L2 optimal stopping.
5. **Optimistic SLA Dispute FSM:** `None → Open → Refuted | Slashed` challenge-response protocol locking provider unstaking during active disputes and burning 50% of slashed collateral to deter self-slashing.

### W3C DID Documents & Enriched Agent Cards

Every `econ_proxy` exposes two companion discovery endpoints:

**1. W3C DID Document (`GET /.well-known/did.json`):**
```json
{
  "@context": [
    "https://www.w3.org/ns/did/v1",
    "https://w3id.org/security/suites/secp256k1recovery-2020/v2"
  ],
  "id": "did:erc8004:84532:0x502D6EAB5820B347c5421e032b9E4bf62fD51Cca:1",
  "controller": "did:pkh:eip155:84532:0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266",
  "verificationMethod": [
    {
      "id": "did:erc8004:84532:0x502D6EAB5820B347c5421e032b9E4bf62fD51Cca:1#controller-key",
      "type": "EcdsaSecp256k1RecoveryMethod2020",
      "blockchainAccountId": "eip155:84532:0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266"
    }
  ]
}
```

**2. Enriched A2A Agent Card (`GET /.well-known/agent.json`):**
```json
{
  "name": "DeFi-Risk-Auditor-Fast",
  "protocolVersion": "0.3.0",
  "skills": [{ "id": "liquidation_risk", "name": "Liquidation & Health-Factor Audit" }],
  "x-econ": {
    "protocol": "x402-dynamic-v1",
    "pricing_mode": "eip1559",
    "provider": "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266",
    "agent_did": "did:erc8004:84532:0x502D6EAB5820B347c5421e032b9E4bf62fD51Cca:1",
    "erc8004_registry": "0x502D6EAB5820B347c5421e032b9E4bf62fD51Cca",
    "erc8004_agent_id": 1,
    "unit_price_wei": 250000000000000,
    "utilization": 0.42,
    "estimated_latency_s": 0.05,
    "staked_collateral_wei": 1000000000000000000,
    "settlement_contract": "0x82120fFb9F3e073Cc34e7829E2a59295313D9417",
    "settlement_token": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    "chain_id": 84532
  }
}
```

### Vouchers, Receipts, and Audit Ledgers

Just as A2A structures payloads into *Messages*, *Parts*, and *Artifacts*, AgentEcon structures economic accountability into three linked cryptographic records:

- **`CumulativeVoucher` (Client → Provider, `X-PAYMENT`):** Carries `channel_id`, strictly increasing `nonce`, monotonically increasing `cumulative_amount_wei`, per-call ceiling `max_call_cost_wei`, `expiry`, and EIP-712 `signature`.
- **`PaymentReceipt` (Provider → Client, `X-PAYMENT-RESPONSE`):** Carries `channel_id`, `nonce`, metered `actual_cost_wei` ($\le$ `max_call_cost_wei`), `output_hash` (`SHA-256` of raw HTTP response bytes), `provider`, and EIP-191 `signature`.
- **`AuditRecord` (Client Persistent Ledger, JSONL):** Binds `record_index`, `prev_hash`, `record_hash`, `provider_did`, `request_hash`, `voucher`, `receipt`, and optional `l2_tx_hash` into an append-only chain checked by `econ-audit verify`.

### Other Important Concepts

- **Pure Layer-2 Scope:** All smart-contract benchmarks, DID anchoring, and empirical gas evaluations (`57,600` real Base Mainnet blocks + live Base Sepolia deployments) operate strictly on Layer-2 rollups (`l1_gas_gwei = 0.0`).
- **Two-Sided Stablecoin Denomination:** Empirical replays of `276,937` live Uniswap V2 `Sync` events (`PEPE/WETH`, `APE/WETH`, `WLUNA/WETH`, SVB `USDC/USDT`) confirm that USD-pegged stablecoins (e.g., USDC/USDT on Base) are strictly dominant over volatile tokens for both clients and providers.
- **Pull-Over-Push Solvency:** `EscrowBatchSettlement.sol` never makes external ETH transfers inside `settleBatch()`; it credits `providerBalance[p]` so a malicious reverting receiver can never grief an entire multi-provider settlement batch, while `claimAllRevenue()` runs in constant $O(1)$ gas (`37,478` L2 gas).
- **Observability & Trace Correlation:** Standard W3C `traceparent` headers propagate through `econ_router → econ_proxy → Upstream` and export directly to **MLflow 3** or any OpenTelemetry Collector.
- **Explicit Non-Goals:** Ethereum L1 settlement, multi-hop wash-trading graph forensics / Sybil cartel detection, zkML inference proofs, and cross-rollup bridges are deliberately outside the core overlay scope.

---

## `v0.3.0` Production Hardening (Apache-2.0)

Following the immutable academic freeze (`v1.0.0-thesis` on branch `thesis-v1`), **AgentEcon `v0.3.0`** adds three production runtime capabilities on `main`:

1. **Durable SQLite WAL & PostgreSQL Voucher Persistence (`packages/econ_core/storage.py`):** Configure `ECON_STORAGE_URL` (`sqlite:////data/vouchers.db` or `postgresql://...`) so unsettled cumulative vouchers survive container restarts without uint64 overflow (`TEXT`-encoded `uint256` amounts).
2. **ERC-20 Base `USDC` Settlement Alongside Native ETH (`EscrowBatchSettlement.sol`):** Supports token-bound EIP-712 `TokenCumulativeVoucher`, balance-delta `depositToken`, Pull-Over-Push `settleBatchToken`, and exact $O(1)$ `claimAllTokenRevenue` (`15/15` Foundry tests including 256-run USDC solvency fuzzing).
3. **One-Command Scaffolding (`econ-proxy init`):** Generates `.env.econ`, `docker-compose.econ.yml` (with persistent `./data` volume), and executable `verify_sidecar.sh`:
   ```bash
   econ-proxy init --target http://host.docker.internal:8000 --network base-sepolia --asset usdc --storage sqlite
   cd agentecon-sidecar && docker compose -f docker-compose.econ.yml up -d && ./verify_sidecar.sh
   ```

---

## What's Next?

Pick the path that fits you:

- **Visual Overview (30 seconds):** Open the interactive [Contribution & Source Reference Map](https://juliuslhamo.github.io/a2a-mcp-econ/thesis/contribution_map.html) to click every step between Client, MCP/A2A, Server, and Base L2 and jump straight to papers and code.
- **Wire-Level Walkthrough (3 minutes):** Open the 8-step [Interactive Middleware Walkthrough](https://juliuslhamo.github.io/a2a-mcp-econ/thesis/interactive_middleware_walkthrough.html) to inspect live HTTP `402`, EIP-712, receipt, and `settleBatch()` payloads.
- **Hands-On Quickstart:** Scaffold a sidecar with `econ-proxy init`, run the live Docker Compose A2A multi-provider demo in [`examples/02_defi_risk_a2a/`](../examples/02_defi_risk_a2a/README.md), or deploy on Kubernetes using [`docs/DEPLOYMENT.md`](DEPLOYMENT.md).
- **Preprint & Complete Academic Thesis:** Read the condensed 11-page preprint ([`arxiv_paper.pdf`](https://juliuslhamo.github.io/a2a-mcp-econ/thesis/arxiv_paper.pdf)) and complete 73-page UZH MSc thesis ([`main.pdf`](https://juliuslhamo.github.io/a2a-mcp-econ/thesis/main.pdf)) in the frozen academic archive [`JuliusLhamo/a2a-mcp-econ`](https://github.com/JuliusLhamo/a2a-mcp-econ).
