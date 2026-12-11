# System Architecture & Agent Stack

Amortia operates as a **non-invasive economic, identity, and audit control plane** sitting directly on top of standard HTTP-based MCP and A2A transports.

---

## Where Amortia Fits in the Agent Stack

Each layer of the modern agent stack answers a distinct engineering concern:

```mermaid
flowchart TB
    subgraph L4["Layer 4 — Economic, Identity & Audit Middleware (Amortia)"]
        A1["W3C DID Identity (did:erc8004) · HTTP 402 Dynamic Pricing · EIP-712 Channels · SHA-256 Receipts · L2 Batch Settlement"]
    end
    subgraph L3["Layer 3 — Agent-to-Agent Coordination (A2A)"]
        A2["Agent Cards (/.well-known/agent.json) · Task Delegation · Multi-Turn Negotiation"]
    end
    subgraph L2["Layer 2 — Tool & Data Context (MCP)"]
        A3["JSON-RPC 2.0 (/mcp) · tools/list · tools/call · Resources & Prompts"]
    end
    subgraph L1["Layer 1 — Reasoning & Execution"]
        A4["LLMs (vLLM, Claude, GPT, Gemini) · Frameworks (LangGraph, CrewAI, ADK, FastMCP)"]
    end

    L4 --> L3 --> L2 --> L1
```

- **MCP** connects an agent to stateless tools and data sources (`POST /mcp`).
- **A2A** lets autonomous agents discover each other (`/.well-known/agent.json`) and delegate complex tasks (`POST /a2a`).
- **Amortia** wraps both protocols over standard HTTP headers and `.well-known` discovery documents—adding congestion pricing, hard spend firebreaks, cryptographic provenance, and amortized settlement without modifying MCP/A2A schemas or upstream business logic.

---

## End-to-End Component Topology

```mermaid
flowchart LR
    subgraph ClientSide["Client / Orchestrator"]
        Agent["LLM / IDE Agent"]
        Router["econ_router / amortia-bridge<br/>Budget Cap · DID Check · Receipt Audit"]
        Ledger[("Hash-Chained<br/>JSONL Audit Ledger")]
    end

    subgraph ProviderSide["Provider Pod / Host (Isolated Internal Network)"]
        Proxy["amortia-proxy (:8080)<br/>HTTP 402 · EIP-1559 / AMM · /metrics · OTLP"]
        Store[("Voucher Store<br/>SQLite WAL / Postgres")]
        Upstream["Unmodified MCP or A2A Server (:8000)<br/>Not publicly exposed"]
    end

    subgraph Settlement["Base Layer-2 (8453 / 84532)"]
        Settler["amortia-settler<br/>Guarded L2 DP Daemon"]
        Escrow["EscrowBatchSettlement.sol<br/>ETH + ERC-20 USDC"]
        Reg["ERC-8004 Registry &<br/>StakeSlashingAdapter.sol"]
    end

    Agent --> Router
    Router --> Ledger
    Router -- "HTTP + X-PAYMENT / X-PAYMENT-RESPONSE" --> Proxy
    Proxy --> Store
    Proxy -- "127.0.0.1 / Private Bridge" --> Upstream
    Settler -- "POST /admin/settle" --> Proxy
    Proxy -- "settleBatch / settleBatchToken" --> Escrow
    Router -. "Optional eth_call ownerOf()" .-> Reg
```

### Key Architectural Boundaries

1. **Zero Upstream Coupling:** Your MCP or A2A container listens only on `127.0.0.1:8000` (Kubernetes Pod sidecar) or an internal Docker bridge network. It never handles wallets, private keys, EIP-712 signatures, or pricing logic.
2. **Free Discovery Passthrough:** Read-only protocol discovery calls (`GET /healthz`, `GET /econ/status`, `GET /.well-known/did.json`, `GET /.well-known/agent.json`, `tools/list`, `resources/list`, `prompts/list`, `initialize`, `ping`) pass through without requiring payment headers.
3. **Off-Chain Fast Path, On-Chain Finality:** Every metered `tools/call` or `tasks/send` executes entirely off-chain over HTTP (~9–10 ms proxy overhead for signature verification and receipt signing). On-chain transactions occur asynchronously via `POST /admin/settle` in batches across all active client channels.
4. **Zero-Crypto Enterprise Mode:** Setting `ECON_NETWORK=anvil` (or omitting RPC settlement) disables on-chain broadcasts while keeping 100% of the EIP-1559 congestion pricing, hard budget caps, retry-storm cutoff, Prometheus `/metrics`, MLflow OTLP traces, and signed `SHA-256` audit receipts active.

---

## Repository Package Layout

```text
amortia/
├── packages/
│   ├── amortia/        # Top-level convenience facade (`import amortia`)
│   ├── econ_core/      # Pricing, EIP-712 vouchers, W3C DID, SQLite/Postgres storage, audit verifier
│   ├── econ_proxy/     # FastAPI sidecar app, CLI (`init`), ASGI/FastMCP middleware, metrics, OTLP, settler daemon
│   └── econ_router/    # EconomicMCPClient, MultiProviderA2ARouter, stdio `amortia-bridge`
├── contracts/
│   ├── src/            # EscrowBatchSettlement.sol, StakeSlashingAdapter.sol, MockERC8004Registry.sol
│   ├── script/         # DeployBase.s.sol (Base Mainnet 8453 & Base Sepolia 84532)
│   └── test/           # Foundry unit + 1,000-run fuzz tests
├── deploy/
│   ├── docker-compose.sidecar.yml
│   ├── k8s-sidecar.yaml
│   └── observability/  # Prometheus, alert rules, auto-provisioned Grafana dashboard
├── charts/econ-proxy/  # Production Helm v3 chart (Gateway & Sidecar topologies)
└── examples/           # 6 self-contained runnable blueprints (MCP, A2A, K8s, MLflow)
```
