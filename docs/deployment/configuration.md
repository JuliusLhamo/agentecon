# Configuration & Environment Reference

`amortia-proxy` follows 12-factor configuration precedence:

```text
Explicit CLI Flag  >  Environment Variable (ECON_*)  >  Network Preset (ECON_NETWORK)  >  Built-In Default
```

---

## 1. Network Presets (`ECON_NETWORK`)

| Preset | `chain_id` | `rpc_url` | `settlement_contract` | `erc8004_registry` | Canonical USDC (`--asset usdc`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **`anvil`** *(default)* | `31337` | `http://127.0.0.1:8545` | `0x0000...1234` (override after local deploy) | `0x0000...8004` | *(none)* |
| **`base-sepolia`** | `84532` | `https://sepolia.base.org` | `0x82120fFb9F3e073Cc34e7829E2a59295313D9417` | `0x502D6EAB5820B347c5421e032b9E4bf62fD51Cca` | `0x036CbD53842c5426634e7929541eC2318f3dCF7e` |
| **`base-mainnet`** | `8453` | `https://mainnet.base.org` | *(set `ECON_SETTLEMENT_CONTRACT` after deploy)* | *(set `ECON_ERC8004_REGISTRY`)* | `0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913` |

`base-sepolia` also pre-wires `StakeSlashingAdapter` at `0x57b8217e491fE1F2d13d04fb7b56e3e08D5d1e15`.

---

## 2. Complete `ECON_*` Environment Variable Table

### Core & Pricing
| Environment Variable | CLI Flag | Default | Description |
| :--- | :--- | :--- | :--- |
| `ECON_TARGET` | `--target` | *(required)* | Upstream unmodified MCP/A2A base URL |
| `ECON_NETWORK` | `--network` | `anvil` | Network preset (`anvil`, `base-sepolia`, `base-mainnet`) |
| `ECON_HOST` | `--host` | `127.0.0.1` (`0.0.0.0` in Docker) | Bind interface |
| `ECON_PORT` | `--port` | `8080` | Bind TCP port (also read by Docker `HEALTHCHECK`) |
| `ECON_PRICING` | `--pricing` | `eip1559` | Dynamic pricing controller: `eip1559` or `amm` |
| `ECON_BASE_FEE_WEI` | `--base-fee-wei` | `100000000000000` | Initial unit price in base units (wei or USDC micro-units) |
| `ECON_MAX_CAPACITY` | `--max-capacity` | `4.0` | Provider utilization capacity per epoch |
| `ECON_EPOCH_CALLS` | `--epoch-calls` | `4` | Paid calls per EIP-1559 adjustment window |

### Identity, Persistence & Settlement
| Environment Variable | CLI Flag | Default | Description |
| :--- | :--- | :--- | :--- |
| `ECON_PROVIDER_KEY` | `--provider-key` | *(Anvil dev key)* | Provider EVM private key (use K8s/Docker Secret in prod) |
| `ECON_AGENT_ID` | `--agent-id` | `1` | Registered ERC-8004 agent ID for `did:erc8004` |
| `ECON_ERC8004_REGISTRY` | `--erc8004-registry` | *(from preset)* | ERC-8004 Identity Registry address |
| `ECON_CHAIN_ID` | `--chain-id` | *(from preset)* | Override EVM chain ID |
| `ECON_SETTLEMENT_CONTRACT` | `--settlement-contract` | *(from preset)* | Override `EscrowBatchSettlement` address |
| `ECON_SETTLEMENT_TOKEN` | `--settlement-token` | `native` | `native` (ETH) or ERC-20 token address (e.g., Circle USDC) |
| `ECON_SLA_CONTRACT` | `--sla-contract` | *(from preset)* | Optional `StakeSlashingAdapter` address (enables `X-SLA-COMMITMENT`) |
| `ECON_RPC_URL` | `--rpc-url` | *(from preset)* | EVM JSON-RPC endpoint for `POST /admin/settle` |
| `ECON_STORAGE_URL` | `--storage-url` | `memory://` | Voucher persistence DSN (`memory://`, `sqlite:///...`, `postgresql://...`) |

### Observability
| Environment Variable | CLI Flag | Default | Description |
| :--- | :--- | :--- | :--- |
| `ECON_LOG_FORMAT` | `--log-format` | `text` | Structured audit log format (`text` or `json`) |
| `ECON_MLFLOW_TRACKING_URI` | `--mlflow-tracking-uri` | *(disabled)* | MLflow 3.6+ URI (also reads `MLFLOW_TRACKING_URI`) |
| `ECON_MLFLOW_EXPERIMENT` | `--mlflow-experiment` | `econ-proxy` | MLflow experiment name |
| `ECON_OTLP_ENDPOINT` | `--otlp-endpoint` | *(derived)* | Explicit OTLP/HTTP traces URL (also reads `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`) |

### Optional Amortia Cloud Control Plane
| Environment Variable | CLI Flag | Default | Description |
| :--- | :--- | :--- | :--- |
| `ECON_CLOUD_URL` | `--cloud-url` | *(disabled)* | Amortia Cloud base URL (e.g., `https://app.amortia.cloud`) |
| `ECON_CLOUD_API_KEY` | `--cloud-api-key` | *(disabled)* | Scoped organization API key (`amk_live_...`) |
| `ECON_CLOUD_AGENT_ID` | `--cloud-agent-id` | `default-agent` | Policy ID in Amortia Cloud (overridable per call via `X-Agent-Id`) |
| `ECON_CLOUD_FAIL_MODE` | `--cloud-fail-mode` | `closed` | Behavior if control plane is unreachable: `closed` (HTTP `503`) or `open` |
| `ECON_CLOUD_USD_PER_UNIT` | `--cloud-usd-per-unit` | `0.05` | USD per metered unit when reporting non-USDC calls to the Spend Firewall |

---

## 3. Proxy HTTP Endpoints Reference

| Method & Path | Auth / Payment | Purpose |
| :--- | :--- | :--- |
| `GET /healthz` | Free | Liveness & readiness probe (`status`, `pricing_mode`, `provider`, `chain_id`, `unit_price_wei`) |
| `GET /econ/status` | Free | Live quote, active channel count, `total_metered_wei`, `total_settled_wei`, `storage_backend`, `x-econ` metadata |
| `GET /metrics` | Free | Prometheus / OpenMetrics scrape endpoint |
| `GET /.well-known/did.json` | Free | W3C DID Core v1.0 JSON-LD document (`did:erc8004`) |
| `GET /.well-known/agent.json` | Free | Upstream A2A Agent Card enriched with live `x-econ` block |
| `POST /mcp` | Discovery free · `tools/call` metered | MCP JSON-RPC 2.0 & Streamable HTTP SSE proxy |
| `POST /a2a` | Metered | A2A JSON-RPC task execution & SSE streaming proxy |
| `POST /admin/settle` | **Internal only** | Flush all unsettled cumulative channels to Base L2 in one batch transaction |
