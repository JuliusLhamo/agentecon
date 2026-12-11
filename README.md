<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/amortia/amortia/main/brand/png/amortia-wordmark-dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/amortia/amortia/main/brand/png/amortia-wordmark-light.png" />
  <img alt="Amortia" src="https://raw.githubusercontent.com/amortia/amortia/main/brand/png/amortia-wordmark-dark.png" width="460" />
</picture>

### Open-Source W3C DID Identity, Dynamic Congestion Pricing, Cryptographic Receipt Auditing & Layer-2 USDC Batch Settlement for Unmodified MCP & A2A Agents

[![PyPI](https://img.shields.io/pypi/v/amortia.svg?color=0052FF)](https://pypi.org/project/amortia/)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![CI](https://github.com/amortia/amortia/actions/workflows/ci.yml/badge.svg)](https://github.com/amortia/amortia/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB.svg?logo=python&logoColor=white)](pyproject.toml)
[![Solidity 0.8.26](https://img.shields.io/badge/solidity-0.8.26-363636.svg?logo=solidity)](contracts/src/EscrowBatchSettlement.sol)
[![Base L2](https://img.shields.io/badge/Base-L2%20ETH%20%2B%20USDC-0052FF.svg)](contracts/src/EscrowBatchSettlement.sol)

[**Interactive Docs**](https://amortia.cloud/) · [**Brand Kit**](https://amortia.cloud/brand/brand-kit.html) · [**Architecture Guide**](docs/WHAT_IS_AMORTIA.md) · [**Deployment Guide**](docs/DEPLOYMENT.md) · [**6 Runnable Examples**](examples/README.md) · [**Academic Thesis & Benchmarks**](https://github.com/JuliusLhamo/a2a-mcp-econ)

</div>

---

<p align="center">
  <img src="https://raw.githubusercontent.com/amortia/amortia/main/docs/assets/hero_architecture.png" alt="Amortia 3-Layer Architecture" width="96%" />
</p>

## Why Amortia?

The **Model Context Protocol (MCP)** standardizes how AI agents call tools, and the **Agent2Agent (A2A)** protocol standardizes how agents collaborate—yet neither answers **who you are paying**, **how congestion is priced**, **how runaway retry loops are stopped**, or **how outputs are cryptographically audited**.

**Amortia** wraps any unmodified MCP server or A2A agent with **zero upstream code changes** (either as a 1-line Python ASGI middleware, a Docker/Kubernetes sidecar, or a local stdio bridge for Claude Desktop & Cursor):

1. **Verifiable Decentralized Identity (`did:erc8004`):** Serves W3C DID Documents (`/.well-known/did.json`) and verifies on-chain ERC-8004 ownership and staked collateral before a single request is sent.
2. **Dynamic Congestion Pricing & Spend Firewall (`x402`):** Enforces EIP-1559 utilization-adaptive base fees or convex Virtual-AMM capacity barriers with hard client-side EIP-712 budget caps that halt runaway LLM retry storms (`24×–31×` spend reduction).
3. **Cryptographic Auditability (`econ-audit`):** Every response returns a provider-signed SHA-256 `output_hash` receipt verified client-side and appended to a tamper-evident hash-chained JSONL ledger (`econ-audit verify`), alongside native **Prometheus `/metrics`**, **Grafana dashboards**, and **OpenTelemetry / MLflow 3** spans.
4. **Layer-2 ETH & ERC-20 USDC Batch Settlement (`EscrowBatchSettlement.sol`):** Off-chain cumulative EIP-712 payment vouchers settle asynchronously on Base L2 with `settleBatch()` / `settleBatchToken()` (`1,130×` L2 gas compression — `78.8` L2 gas/call), **$O(1)$ Pull-Over-Push** payouts, and an autonomous **Guarded-DP `econ-settler`** daemon.

<p align="center">
  <img src="https://raw.githubusercontent.com/amortia/amortia/main/docs/assets/demo_walkthrough.gif" alt="Amortia Live Demo Walkthrough" width="92%" />
</p>

---

## 30-Second Quickstarts

### 1. Install from PyPI (or Run Zero-Install via `uvx`)

```bash
pip install amortia
# Optional extras:
pip install "amortia[observability,postgres]"
```

This installs four production CLIs:
- `econ-proxy` — Non-invasive HTTP/SSE dynamic pricing, W3C DID & receipt-signing sidecar (+ `econ-proxy init`)
- `econ-settler` — Autonomous Guarded-DP Layer-2 batch settlement daemon
- `econ-audit` — Cryptographic offline/on-chain audit ledger verifier
- `mcp-econ-bridge` — Local stdio ↔ paid HTTP MCP bridge for **Claude Desktop, Cursor, Windsurf & Cline**

### 2. Drop-In 1-Line Python Middleware (FastMCP / FastAPI / Starlette)

Zero Docker containers required — wrap any existing ASGI MCP or A2A app in one line:

```python
from econ_proxy.middleware import wrap_asgi_app

# Wrap your existing FastMCP / FastAPI app directly in-process:
app = wrap_asgi_app(
    mcp_app,
    pricing_mode="eip1559",
    initial_unit_price_wei=10**14,
    storage_url="sqlite:///./econ_vouchers.db",  # survives restarts
)
```

Every call automatically gains `/.well-known/did.json`, `GET /metrics` (Prometheus), `x402` dynamic pricing, SSE token metering, and signed SHA-256 receipts.

### 3. Connect Claude Desktop / Cursor to Paid Remote MCP Servers

Add `mcp-econ-bridge` to your `claude_desktop_config.json` or `.cursor/mcp.json` to cap spend per session and persist verifiable `econ-audit` receipts locally:

```json
{
  "mcpServers": {
    "paid-risk-mcp": {
      "command": "uvx",
      "args": [
        "--from", "amortia",
        "mcp-econ-bridge",
        "--url", "https://mcp.example.com",
        "--private-key", "${ECON_CLIENT_KEY}",
        "--budget-wei", "5000000000000000",
        "--audit-log", "~/.amortia/audit.jsonl"
      ]
    }
  }
}
```

### 4. Sidecar + Pre-Built Prometheus & Grafana Stack

```bash
# Scaffold a production docker-compose + .env in the current folder
econ-proxy init --target http://host.docker.internal:8000 --network base-sepolia --storage sqlite

# Or launch the live dual-provider A2A marketplace + Prometheus & Grafana (:3000)
docker compose -f examples/02_defi_risk_a2a/docker-compose.yml up -d --build --wait
docker compose -f deploy/observability/docker-compose.observability.yml up -d
python examples/02_defi_risk_a2a/client.py
econ-audit verify /tmp/defi_risk_a2a_audit.jsonl
```

---

## Repository Structure

| Path | Description |
| :--- | :--- |
| [`packages/econ_core/`](packages/econ_core/) | EIP-712 voucher & receipt cryptography, W3C `did:erc8004`, EIP-1559/Virtual-AMM pricing engines, SQLite/PostgreSQL `VoucherStore`, `econ-audit` CLI, OpenTelemetry helpers |
| [`packages/econ_proxy/`](packages/econ_proxy/) | FastAPI reverse proxy sidecar, 1-line `wrap_asgi_app` / `wrap_fastmcp` middleware, SSE streaming token metering, `GET /metrics` Prometheus exporter, `econ-settler` Guarded-DP daemon |
| [`packages/econ_router/`](packages/econ_router/) | `EconomicMCPClient`, `EconomicA2ARouter` (urgency-aware routing + failover + budget circuit breaker), and `mcp-econ-bridge` stdio CLI |
| [`contracts/`](contracts/) | Solidity `0.8.26` Foundry suite: `EscrowBatchSettlement.sol` (ETH + ERC-20 USDC, $O(1)$ Pull-Over-Push), `MockERC8004Registry.sol`, `SLASlashingAdapter.sol`, `MockUSDC.sol` (15/15 unit + fuzz tests) |
| [`charts/econ-proxy/`](charts/econ-proxy/) | Production Helm v3 chart (Gateway or Pod Sidecar, HPA, PDB, Ingress, `ServiceMonitor`, `CronJob` settler) |
| [`deploy/`](deploy/) | Docker Compose sidecar, Kubernetes manifests, and auto-provisioned Prometheus + Grafana + Alertmanager stack |
| [`examples/`](examples/) | 6 self-contained runnable blueprints (GPU/vLLM RAG MCP, DeFi Risk A2A marketplace, SQLite/ClickHouse pay-per-query MCP, AMM Kubernetes sandbox, zero-crypto budget firewall, MLflow 3 tracing) |
| [`tests/`](tests/) | Unit, plugin, storage, streaming, Prometheus, and live Foundry Anvil on-chain settlement integration tests |

---

## Verified Base Sepolia Contracts (`chainId: 84532`)

| Contract | Address | Role |
| :--- | :--- | :--- |
| `EscrowBatchSettlement` | [`0x82120fFb9F3e073Cc34e7829E2a59295313D9417`](https://sepolia.basescan.org/address/0x82120fFb9F3e073Cc34e7829E2a59295313D9417) | Cumulative EIP-712 batch settlement (ETH & ERC-20 USDC) + $O(1)$ Pull-Over-Push claims |
| `MockERC8004Registry` | [`0x502D6EAB5820B347c5421e032b9E4bf62fD51Cca`](https://sepolia.basescan.org/address/0x502D6EAB5820B347c5421e032b9E4bf62fD51Cca) | Decentralized `did:erc8004` identity & collateral registry |
| `SLASlashingAdapter` | [`0x57b8217e491fE1F2d13d04fb7b56e3e08D5d1e15`](https://sepolia.basescan.org/address/0x57b8217e491fE1F2d13d04fb7b56e3e08D5d1e15) | Closed-loop schema & latency SLA dispute slashing |

---

## Development & Testing

```bash
# Python lint + unit & integration tests
ruff check packages examples tests
pytest -v

# Solidity unit + 256-run fuzz tests (requires Foundry)
cd contracts && forge test -vv
```

## Research & Citation

Amortia originated from an MSc thesis in Artificial Intelligence at the **University of Zurich (BDLT Group)**. For the complete thesis, 1,000-agent simulator, and 57,600-block Base Mainnet L2 empirical benchmarks, see the frozen academic research repository: [**`JuliusLhamo/a2a-mcp-econ`**](https://github.com/JuliusLhamo/a2a-mcp-econ) (tag `v1.0.0-thesis`).

## License & Copyright

Copyright &copy; 2026 **Julius Lhamo Landes** (**Amortia™**).

The open-source software in this repository is licensed under the [Apache License 2.0](LICENSE) (see [NOTICE](NOTICE)). The **Amortia™** name, Amortia Prism logo, brand assets in `brand/`, and the commercial `Amortia Cloud` control plane are proprietary assets of Julius Lhamo Landes (all rights reserved). See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) for guidelines.
