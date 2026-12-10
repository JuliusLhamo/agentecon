# Deploying `econ-proxy` as a Docker or Kubernetes Sidecar

`econ-proxy` is a **zero-modification economic sidecar** for any existing **MCP** (`POST /mcp`) tool server or **A2A** (`POST /a2a`, `GET /.well-known/agent.json`) specialist agent. You keep your agent code completely untouched and place `econ-proxy` in front of it to add:

- **Decentralized Identity (`did:erc8004`):** Serves a W3C DID Core v1.0 JSON-LD document at `GET /.well-known/did.json` binding the agent's on-chain ERC-8004 ID to its EVM signing key.
- **Dynamic Congestion Pricing:** EIP-1559 utilization-driven base-fee adjustment (`eip1559`) or Virtual-AMM curve (`amm`).
- **HTTP `402` (`x402`) Micro-Payment Channels & Cryptographic Auditability:** Off-chain EIP-712 cumulative vouchers with client-verified metered post-call receipts (`X-PAYMENT-RESPONSE`, `SHA-256` `output_hash`), hash-chained JSONL audit logs (`econ-audit verify`), and signed SLA commitments (`X-SLA-COMMITMENT`).
- **Non-Invasive A2A Agent Card Enrichment:** Automatically injects live `x-econ` DID, pricing, stake, and settlement metadata into `GET /.well-known/agent.json`.
- **On-Chain L2-Only Batch Settlement:** One-click `POST /admin/settle` calling `EscrowBatchSettlement.settleBatch` on **Base Sepolia** (or any low-fee EVM Layer-2 / local Anvil node).

---

## 1. Sidecar Architecture

```text
                       Public / Client Network (:8080)
                                     │
                 ┌───────────────────▼────────────────────┐
                 │  econ-proxy (Docker / K8s Sidecar)     │
                 │  ghcr.io/juliuslhamo/econ-proxy:latest │
                 │                                        │
                 │  • GET  /healthz      (readiness/live) │
                 │  • GET  /econ/status  (live price/DID) │
                 │  • GET  /.well-known/did.json   (W3C)  │
                 │  • GET  /.well-known/agent.json (+x-econ)
                 │  • POST /mcp, /a2a    (HTTP 402 + EIP-712)
                 │  • POST /admin/settle (L2 settleBatch) │
                 └───────────────────┬────────────────────┘
                                     │ Private Pod / Bridge Network (:8000)
                                     │ (unmodified upstream; not publicly exposed)
                 ┌───────────────────▼────────────────────┐
                 │  Your Unmodified MCP / A2A Server      │
                 │  (Python, Node/TS, Go, Rust, vLLM...)  │
                 └────────────────────────────────────────┘
```

> **Security Rule:** Keep your upstream MCP/A2A container bound only to an internal Docker network or Pod `127.0.0.1` so clients cannot bypass `econ-proxy`.

---

## 2. 60-Second Quickstart (`docker run`)

Pre-built multi-architecture images (`linux/amd64` and `linux/arm64` for Apple Silicon / AWS Graviton) are published automatically via GitHub Actions to **GitHub Container Registry (GHCR)**:

```bash
docker pull ghcr.io/juliuslhamo/econ-proxy:latest
```

### Option A: Wrap a local MCP/A2A server on your host machine (Base Sepolia preset)

`ECON_NETWORK=base-sepolia` automatically wires `chainId=84532`, our Basescan-verified `EscrowBatchSettlement` (`0x82120fFb9F3e073Cc34e7829E2a59295313D9417`), `StakeSlashingAdapter` (`0x57b8217e491fE1F2d13d04fb7b56e3e08D5d1e15`), and `https://sepolia.base.org`:

```bash
export ECON_PROVIDER_KEY="0x<YOUR_PROVIDER_PRIVATE_KEY>"

docker run --rm -p 8080:8080 \
  --add-host=host.docker.internal:host-gateway \
  -e ECON_TARGET=http://host.docker.internal:8000 \
  -e ECON_NETWORK=base-sepolia \
  -e ECON_PRICING=eip1559 \
  -e ECON_PROVIDER_KEY="$ECON_PROVIDER_KEY" \
  ghcr.io/juliuslhamo/econ-proxy:latest
```

Verify the sidecar is healthy, serving its W3C DID document, and exposing live quotes:

```bash
curl -s http://localhost:8080/healthz
curl -s http://localhost:8080/.well-known/did.json | python3 -m json.tool
curl -s http://localhost:8080/econ/status | python3 -m json.tool
```

### Option B: Local development without testnet funds (Anvil preset)

Omit `ECON_PROVIDER_KEY` and set `ECON_NETWORK=anvil` to use the built-in local Anvil test key (`chainId=31337`):

```bash
docker run --rm -p 8080:8080 \
  --add-host=host.docker.internal:host-gateway \
  -e ECON_TARGET=http://host.docker.internal:8000 \
  -e ECON_NETWORK=anvil \
  ghcr.io/juliuslhamo/econ-proxy:latest
```

### Option C: Full local demo stack (Anvil + unmodified MCP & A2A servers + proxies)

Clone the repository and launch the reference 5-container demo stack:

```bash
git clone https://github.com/JuliusLhamo/a2a-mcp-econ.git
cd a2a-mcp-econ
docker compose up --build
```

This starts:
- `anvil` local EVM node on `http://localhost:8545`
- `econ-proxy-mcp` on `http://localhost:8080` wrapping `examples.mcp_tool_server.server:app` (`:8000`)
- `econ-proxy-a2a` on `http://localhost:8081` wrapping `examples.a2a_specialist_agent.server:app` (`:8001`)

---

## 3. Production Drop-In Templates

### Docker Compose Sidecar

Use [`deploy/docker-compose.sidecar.yml`](../deploy/docker-compose.sidecar.yml) to pair your existing container with `econ-proxy` on a private bridge network:

```bash
export ECON_PROVIDER_KEY="0x<YOUR_PROVIDER_PRIVATE_KEY>"
docker compose -f deploy/docker-compose.sidecar.yml up -d
```

Edit `your-agent.image` (or `build:`) in `deploy/docker-compose.sidecar.yml` to point to your own MCP/A2A container listening on port `8000`.

### Kubernetes Helm Chart (Recommended for Production)

Deploy `econ-proxy` either as a **standalone reverse-proxy gateway** or a **co-located Pod sidecar** with HPA, PDB, Ingress, and an automated `POST /admin/settle` `CronJob` using [`charts/econ-proxy/`](../charts/econ-proxy/README.md):

```bash
kubectl create secret generic econ-proxy-secret \
  --from-literal=provider-key="0x<YOUR_PROVIDER_PRIVATE_KEY>"

# Production Base Sepolia Pod Sidecar + Scheduled L2 Settlement + HPA:
helm upgrade --install my-mcp-econ charts/econ-proxy \
  -f charts/econ-proxy/values-base-sepolia.yaml \
  --set upstreamSidecar.image.repository=ghcr.io/your-org/your-mcp-server \
  --set upstreamSidecar.image.tag=v1.0.0
```

### Raw Kubernetes Sidecar Manifest

Alternatively, use the standalone manifest [`deploy/k8s-sidecar.yaml`](../deploy/k8s-sidecar.yaml) to deploy `econ-proxy` alongside your agent container inside the same Pod (communicating over `http://127.0.0.1:8000` with zero network hop overhead, non-root `securityContext`, read-only root filesystem, and `/healthz` probes):

```bash
kubectl create secret generic econ-proxy-secret \
  --from-literal=provider-key="0x<YOUR_PROVIDER_PRIVATE_KEY>"

kubectl apply -f deploy/k8s-sidecar.yaml
```

- **Drop-In Application Examples:** See [`examples/README.md`](../examples/README.md) for six runnable Layer-2 blueprints (GPU/vLLM RAG MCP, multi-provider DeFi risk-audit A2A marketplace with `did:erc8004` + `econ-audit`, pay-per-query SQLite/ClickHouse data gateway, Virtual-AMM Kubernetes sandbox pool, zero-crypto enterprise budget firewall, and MLflow 3 OTLP tracing).

---

## 4. Environment Variable Reference (`ECON_*`)

Every CLI flag on `econ-proxy` has a matching 12-factor environment variable. Explicit CLI flags override environment variables, which override network presets (`anvil` or `base-sepolia`).

| Environment Variable | CLI Flag | Default | Description |
| :--- | :--- | :--- | :--- |
| `ECON_TARGET` | `--target` | *(required)* | Upstream unmodified MCP/A2A base URL (e.g., `http://your-agent:8000`) |
| `ECON_NETWORK` | `--network` | `anvil` | Network preset: `anvil` (`31337`) or `base-sepolia` (`84532` + verified contracts) |
| `ECON_HOST` | `--host` | `0.0.0.0` *(in Docker)* / `127.0.0.1` *(CLI)* | Bind interface |
| `ECON_PORT` | `--port` | `8080` | Bind port (also read by Docker `HEALTHCHECK`) |
| `ECON_PRICING` | `--pricing` | `eip1559` | Pricing engine: `eip1559` or `amm` |
| `ECON_BASE_FEE_WEI` | `--base-fee-wei` | `100000000000000` (`1e14`) | Initial per-unit price in wei |
| `ECON_MAX_CAPACITY` | `--max-capacity` | `4.0` | Provider utilization capacity per epoch |
| `ECON_EPOCH_CALLS` | `--epoch-calls` | `4` | Number of paid calls per EIP-1559 base-fee adjustment epoch |
| `ECON_AGENT_ID` | `--agent-id` | `1` | On-chain ERC-8004 agent identity ID (`did:erc8004:...`) |
| `ECON_ERC8004_REGISTRY` | `--erc8004-registry` | *(from preset)* | Override `MockERC8004Registry` address for W3C DID resolution |
| `ECON_PROVIDER_KEY` | `--provider-key` | *(Anvil dev key)* | Provider EVM private key used to sign receipts, SLAs, and `settleBatch` txs |
| `ECON_CHAIN_ID` | `--chain-id` | *(from preset)* | Override EVM chain ID |
| `ECON_SETTLEMENT_CONTRACT` | `--settlement-contract` | *(from preset)* | Override `EscrowBatchSettlement` address |
| `ECON_SLA_CONTRACT` | `--sla-contract` | *(from preset)* | Override `StakeSlashingAdapter` address (enables `X-SLA-COMMITMENT` header) |
| `ECON_RPC_URL` | `--rpc-url` | *(from preset)* | Override EVM JSON-RPC endpoint for `POST /admin/settle` |
| `ECON_LOG_FORMAT` | `--log-format` | `text` | Structured audit log format: `text` or `json` |
| `ECON_MLFLOW_TRACKING_URI` | `--mlflow-tracking-uri` | *(disabled)* | MLflow 3.6+ server URI for native OTLP trace export (`/v1/traces`) |
| `ECON_MLFLOW_EXPERIMENT` | `--mlflow-experiment` | `econ-proxy` | MLflow experiment name (auto-created on startup if absent) |
| `ECON_OTLP_ENDPOINT` | `--otlp-endpoint` | *(derived from MLflow)* | Optional explicit OTLP/HTTP traces URL (Grafana/Jaeger/Datadog) |

### Built-In `base-sepolia` Preset Contracts

| Contract | Address (`chainId 84532`) |
| :--- | :--- |
| `EscrowBatchSettlement` | `0x82120fFb9F3e073Cc34e7829E2a59295313D9417` |
| `StakeSlashingAdapter` | `0x57b8217e491fE1F2d13d04fb7b56e3e08D5d1e15` |
| `MockERC8004Registry` | `0x502D6EAB5820B347c5421e032b9E4bf62fD51Cca` |

---

## 5. Calling a Proxied Agent from Python (`econ_router`)

Install the lightweight client SDK (`pip install git+https://github.com/JuliusLhamo/a2a-mcp-econ.git`) and call any proxied MCP tool or A2A fleet with automatic HTTP `402` quote negotiation, EIP-712 voucher signing, retry-storm circuit breaking, and congestion failover:

### Single MCP Tool Server (`EconomicMCPClient` + Audit Ledger)

```python
import asyncio
from econ_core.audit import verify_audit_ledger
from econ_router.client import EconomicMCPClient

async def main() -> None:
    client = EconomicMCPClient(
        private_key="0x<CLIENT_PRIVATE_KEY>",
        budget_wei=10**16,
        max_units_per_call=5,
        verify_receipts=True,
        audit_log_path="/tmp/mcp_audit.jsonl",
    )
    response, receipt = await client.call_tool(
        proxy_url="http://localhost:8080",
        tool_name="summarize",
        arguments={"text": "Analyze Q4 Base L2 settlement scaling."},
    )
    print("Result:", response)
    print("Metered cost (wei):", receipt.actual_cost, "SHA-256 Hash:", receipt.output_hash)
    print("Audit valid:", verify_audit_ledger("/tmp/mcp_audit.jsonl").valid)

asyncio.run(main())
```

### Multi-Provider A2A Congestion Router (`MultiProviderA2ARouter` + W3C DID Verification)

```python
import asyncio
from econ_core.identity import ERC8004IdentityResolver
from econ_router.router import MultiProviderA2ARouter

async def main() -> None:
    resolver = ERC8004IdentityResolver(rpc_url="https://sepolia.base.org")
    router = MultiProviderA2ARouter(
        private_key="0x<CLIENT_PRIVATE_KEY>",
        provider_urls=["http://provider-a:8080", "http://provider-b:8080"],
        budget_wei=10**16,
        min_stake_wei=10**17,
        verify_receipts=True,
        identity_resolver=resolver,
        require_verified_identity=True,
        audit_log_path="/tmp/a2a_audit.jsonl",
    )
    selected_url, response, receipt = await router.send_a2a_task(
        task_id="task-001",
        text="Verify ERC-8004 stake and generate report.",
        alpha_urgency_wei_per_s=10**13,
        gamma_risk_wei=10**14,
    )
    print(f"Routed to {selected_url} | cost={receipt.actual_cost} wei")

asyncio.run(main())
```

Verify any client-side hash-chained audit ledger offline (or with live Base Sepolia ERC-8004 owner verification):

```bash
.venv/bin/econ-audit verify /tmp/a2a_audit.jsonl
.venv/bin/econ-audit verify /tmp/a2a_audit.jsonl --rpc-url https://sepolia.base.org
```

---

## 6. Operations: Health Checks, Telemetry & Batch Settlement

- **Liveness / Readiness Probe:** `GET /healthz` returns `200 OK` with `status`, `pricing_mode`, `provider`, `chain_id`, and `unit_price_wei`.
- **Live Economic Telemetry:** `GET /econ/status` returns current unit price, active channel count, `total_metered_wei`, `total_settled_wei`, and full `x-econ` metadata.
- **Triggering On-Chain Batch Settlement:** Call `POST /admin/settle` on a schedule (e.g., via cron, Kubernetes `CronJob`, or our optimal-stopping daemon) to batch all unsettled off-chain channels into a single `EscrowBatchSettlement.settleBatch` transaction:

  ```bash
  curl -X POST http://localhost:8080/admin/settle
  ```

  > **Production Hardening:** Restrict `POST /admin/settle` at your ingress/reverse proxy (e.g., Nginx, Traefik, or Kubernetes NetworkPolicy) so only your internal settlement scheduler can invoke it, and never pass `ECON_PROVIDER_KEY` via command-line arguments on shared hosts (use Kubernetes Secrets or Docker Secrets / environment injection).

---

## 7. Publishing & Package Visibility (Maintainers)

Pushing to `main` or tagging a release (`git tag v0.2.0 && git push --tags`) triggers [`.github/workflows/docker.yml`](../.github/workflows/docker.yml), which:
1. Builds the slim `runtime` target and runs a live container smoke test against `/healthz` and `/econ/status`.
2. Builds and pushes a multi-architecture manifest (`linux/amd64` + `linux/arm64`) to `ghcr.io/juliuslhamo/econ-proxy`.

> **First-Time GHCR Step:** By default, newly created GitHub Packages inherit private visibility. After the first workflow run completes, open **GitHub -> Packages -> `econ-proxy` -> Package settings -> Change visibility -> Public** so external developers can run `docker pull ghcr.io/juliuslhamo/econ-proxy:latest` without logging in.
