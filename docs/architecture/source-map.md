# Architecture & Source Index

Complete mapping between every Amortia subsystem, its underlying standard or paper, its documentation guide, and its exact Apache-2.0 source files in `amortia/amortia`.

---

## Client SDK & Routing (`econ_router`)

| Component | Documentation | Specifications & References | Source Files |
| :--- | :--- | :--- | :--- |
| **W3C DID Verification (`did:erc8004`)** | [W3C DID Identity](../capabilities/identity-and-did.md) | [W3C DID Core v1.0](https://www.w3.org/TR/did-core/), [ERC-8004](https://eips.ethereum.org/EIPS/eip-8004) | [`packages/econ_core/identity.py`](https://github.com/amortia/amortia/blob/main/packages/econ_core/identity.py), [`packages/econ_router/router.py`](https://github.com/amortia/amortia/blob/main/packages/econ_router/router.py) |
| **Urgency-Aware A2A Routing** | [Dynamic Pricing & Routing](../capabilities/dynamic-pricing.md) | [A2A Protocol](https://a2a-protocol.org/latest/), [Roughgarden & Tardos (JACM)](https://doi.org/10.1145/506147.506153) | [`packages/econ_router/router.py`](https://github.com/amortia/amortia/blob/main/packages/econ_router/router.py), [`examples/02_defi_risk_a2a/client.py`](https://github.com/amortia/amortia/blob/main/examples/02_defi_risk_a2a/client.py) |
| **EIP-712 Vouchers & Budget Firewall** | [Python SDK](../sdk/python-sdk.md) | [EIP-712](https://eips.ethereum.org/EIPS/eip-712), [x402](https://www.x402.org), [MCP](https://modelcontextprotocol.io) | [`packages/econ_core/vouchers.py`](https://github.com/amortia/amortia/blob/main/packages/econ_core/vouchers.py), [`packages/econ_router/client.py`](https://github.com/amortia/amortia/blob/main/packages/econ_router/client.py) |
| **IDE & Desktop `stdio` Bridge** | [IDE Bridge](../sdk/ide-bridge.md) | [MCP stdio Transport](https://modelcontextprotocol.io) | [`packages/econ_router/mcp_bridge.py`](https://github.com/amortia/amortia/blob/main/packages/econ_router/mcp_bridge.py) |
| **SHA-256 Receipt Audit (`amortia-audit`)** | [Cryptographic Audit](../capabilities/cryptographic-audit.md) | [EIP-191](https://eips.ethereum.org/EIPS/eip-191), [FIPS 180-4 (SHA-256)](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) | [`packages/econ_core/audit.py`](https://github.com/amortia/amortia/blob/main/packages/econ_core/audit.py), [`tests/test_identity_and_audit.py`](https://github.com/amortia/amortia/blob/main/tests/test_identity_and_audit.py) |

---

## Sidecar Proxy & Middleware (`econ_proxy`)

| Component | Documentation | Specifications & References | Source Files |
| :--- | :--- | :--- | :--- |
| **HTTP 402 Reverse Proxy & Agent Cards** | [8-Step Request Lifecycle](request-lifecycle.md) | [RFC 9110 §15.5.3](https://www.rfc-editor.org/rfc/rfc9110), [RFC 8615](https://www.rfc-editor.org/rfc/rfc8615) | [`packages/econ_proxy/app.py`](https://github.com/amortia/amortia/blob/main/packages/econ_proxy/app.py), [`packages/econ_proxy/cli.py`](https://github.com/amortia/amortia/blob/main/packages/econ_proxy/cli.py) |
| **EIP-1559 & Virtual-AMM Pricing** | [Dynamic Pricing](../capabilities/dynamic-pricing.md) | [EIP-1559](https://eips.ethereum.org/EIPS/eip-1559), [Angeris & Chitra (CFMMs)](https://doi.org/10.1145/3419614.3423251) | [`packages/econ_core/pricing.py`](https://github.com/amortia/amortia/blob/main/packages/econ_core/pricing.py) |
| **1-Line FastMCP / ASGI Middleware** | [Python SDK & FastMCP](../sdk/python-sdk.md) | [ASGI 3.0 Spec](https://asgi.readthedocs.io/) | [`packages/econ_proxy/middleware.py`](https://github.com/amortia/amortia/blob/main/packages/econ_proxy/middleware.py) |
| **SQLite WAL & PostgreSQL Storage + SSE** | [Storage & SSE Streaming](../capabilities/storage-and-streaming.md) | [WHATWG Server-Sent Events](https://html.spec.whatwg.org/multipage/server-sent-events.html) | [`packages/econ_core/storage.py`](https://github.com/amortia/amortia/blob/main/packages/econ_core/storage.py), [`packages/econ_proxy/app.py`](https://github.com/amortia/amortia/blob/main/packages/econ_proxy/app.py) |
| **Prometheus `/metrics` & MLflow 3 OTLP** | [Observability](../capabilities/observability.md) | [OTel GenAI SemConv](https://opentelemetry.io/docs/specs/semconv/gen-ai/), [W3C Trace Context](https://www.w3.org/TR/trace-context/) | [`packages/econ_proxy/metrics.py`](https://github.com/amortia/amortia/blob/main/packages/econ_proxy/metrics.py), [`packages/econ_proxy/telemetry.py`](https://github.com/amortia/amortia/blob/main/packages/econ_proxy/telemetry.py) |

---

## Base Layer-2 Settlement & Operations

| Component | Documentation | Specifications & References | Source Files |
| :--- | :--- | :--- | :--- |
| **Guarded L2 Optimal Stopping (`amortia-settler`)** | [L2 Settlement & Settler](../capabilities/l2-settlement.md) | [OP Stack / Base Specs](https://specs.optimism.io), [Puterman (MDPs)](https://doi.org/10.1002/9780470316887) | [`packages/econ_proxy/settler.py`](https://github.com/amortia/amortia/blob/main/packages/econ_proxy/settler.py) |
| **ETH & Circle USDC Batch Settlement** | [Smart Contracts](../deployment/smart-contracts.md) | [Base Sepolia Basescan](https://sepolia.basescan.org), [Circle USDC](https://developers.circle.com/stablecoins/usdc-contract-addresses) | [`contracts/src/EscrowBatchSettlement.sol`](https://github.com/amortia/amortia/blob/main/contracts/src/EscrowBatchSettlement.sol), [`contracts/script/DeployBase.s.sol`](https://github.com/amortia/amortia/blob/main/contracts/script/DeployBase.s.sol) |
| **SLA Bonding & Slashing** | [Smart Contracts](../deployment/smart-contracts.md) | [ERC-8004](https://eips.ethereum.org/EIPS/eip-8004) | [`contracts/src/StakeSlashingAdapter.sol`](https://github.com/amortia/amortia/blob/main/contracts/src/StakeSlashingAdapter.sol), [`contracts/src/MockERC8004Registry.sol`](https://github.com/amortia/amortia/blob/main/contracts/src/MockERC8004Registry.sol) |
| **Docker & Kubernetes Sidecar Chart** | [Docker](../deployment/docker.md) · [Kubernetes](../deployment/kubernetes.md) | [K8s Sidecar Containers](https://kubernetes.io/docs/concepts/workloads/pods/sidecar-containers/), [Helm OCI](https://helm.sh/docs/topics/registries/) | [`Dockerfile`](https://github.com/amortia/amortia/blob/main/Dockerfile), [`deploy/k8s-sidecar.yaml`](https://github.com/amortia/amortia/blob/main/deploy/k8s-sidecar.yaml), [`charts/econ-proxy/values.yaml`](https://github.com/amortia/amortia/blob/main/charts/econ-proxy/values.yaml) |
