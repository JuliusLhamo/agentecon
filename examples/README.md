# Amortia Application Examples

Self-contained, runnable blueprints demonstrating how unmodified MCP servers and A2A specialist agents integrate **`amortia-proxy`**, **`amortia.router`**, W3C DIDs (`/.well-known/did.json`), Prometheus `/metrics`, and **`amortia-audit`** across six real-world Layer-2 deployment patterns.

| Example | Use Case | Pricing / Network | Deploy Target |
| :--- | :--- | :--- | :--- |
| [**`01_gpu_rag_mcp/`**](01_gpu_rag_mcp/) | Congestion-priced local GPU / vLLM RAG MCP server with retry-storm cutoff | `eip1559` · `base-sepolia` | Docker Compose + local CLI |
| [**`02_defi_risk_a2a/`**](02_defi_risk_a2a/) | Competing `Fast-Premium` vs. `Economy-Batch` DeFi risk-audit A2A marketplace (`did:erc8004` DID discovery, urgency routing, failover, SHA-256 receipt audit, `X-SLA-COMMITMENT`) | `eip1559` + `amm` · `base-sepolia` | Docker Compose (2 sidecars) |
| [**`03_pay_per_query_data_mcp/`**](03_pay_per_query_data_mcp/) | Pay-per-query SQL & analytics MCP gateway (embedded SQLite demo + optional `readonly=1` ClickHouse backend + periodic `POST /admin/settle`) | `eip1559` · `base-sepolia` | Docker Compose + settler sidecar |
| [**`04_amm_sandbox_k8s/`**](04_amm_sandbox_k8s/) | Bounded-slot compute sandbox protected by a convex Virtual-AMM barrier | `amm` · `base-sepolia` | Docker Compose + **Kubernetes** (`k8s-sidecar.yaml`) |
| [**`05_enterprise_budget_firewall/`**](05_enterprise_budget_firewall/) | Internal enterprise budget firewall & runaway-loop shield (zero on-chain funds / zero crypto settlement) | `eip1559` · `anvil` (offline) | Docker Compose + `docker run` |
| [**`06_mlflow_observability/`**](06_mlflow_observability/) | Native MLflow 3 GenAI Tracing (`/v1/traces` OTLP) + structured JSON logs + `amortia-audit` hash-chained receipt ledger | `eip1559` · `base-sepolia` | Docker Compose + MLflow 3 UI (`:5001`) |

### Minimal Reference Stubs
- [`mcp_tool_server/`](mcp_tool_server/): Minimal walking-skeleton MCP JSON-RPC 2.0 server used by integration tests.
- [`a2a_specialist_agent/`](a2a_specialist_agent/): Minimal walking-skeleton A2A specialist server.
- [`live_llm_demo.py`](live_llm_demo.py): Standalone live local LLM retry-storm circuit-breaker demo script.

### Production Kubernetes & Observability
- **Helm Chart ([`charts/amortia-proxy/`](../charts/amortia-proxy/README.md)):** Ready-to-deploy Helm v3 chart supporting standalone Gateway and co-located Pod Sidecar topologies, `values-base-sepolia.yaml` & `values-enterprise-firewall.yaml` presets, Prometheus `ServiceMonitor`, MLflow OTLP `observability:`, HPA, PDB, Ingress, and an optional `POST /admin/settle` `CronJob`.
- **Prometheus & Grafana ([`deploy/observability/`](../deploy/observability/README.md)):** Auto-provisioned dashboard and alert rules scraping `amortia-proxy`'s native `GET /metrics` endpoint.
