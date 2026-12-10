# Example 06 — MLflow 3 GenAI Observability (OTLP Tracing + Structured JSON Logs)

Runs **MLflow 3** (`ghcr.io/mlflow/mlflow:latest`), the unmodified RAG MCP server, and `econ-proxy` configured with `ECON_MLFLOW_TRACKING_URI=http://mlflow:5000` and `ECON_LOG_FORMAT=json`.

Every paid MCP/A2A request emits a structured JSON audit log and a parent/child OpenTelemetry trace directly to MLflow 3's native OTLP endpoint (`/v1/traces`):
- Root span `econ_proxy.mcp.tools_call` (`mlflow.spanType=TOOL`, `gen_ai.usage.output_tokens`, `econ.unit_price_wei`, `econ.actual_cost_wei`, `econ.utilization`, `econ.epoch`, `econ.proxy_overhead_ms`)
- Child spans: `econ_proxy.x402.verify`, `econ_proxy.upstream.forward`, `econ_proxy.receipt.sign`
- Batch settlement span: `econ_proxy.admin.settle` (`econ.tx_hash`, `econ.gas_used`, `econ.channels_settled`)

## Quickstart

```bash
# Start MLflow UI (on :5001 to avoid macOS AirPlay on :5000) + RAG MCP + econ-proxy
ECON_HOST_PORT=8090 docker compose -f examples/06_mlflow_observability/docker-compose.yml up -d --build --wait

# Generate traced calls + EIP-1559 escalation + budget cutoff + hash-chained audit ledger
ECON_PROXY_URL=http://127.0.0.1:8090 .venv/bin/python examples/06_mlflow_observability/client.py

# Verify the client-side cryptographic audit ledger offline via CLI
.venv/bin/econ-audit verify /tmp/mlflow_econ_audit.jsonl

# Inspect structured JSON logs from econ-proxy
docker compose -f examples/06_mlflow_observability/docker-compose.yml logs econ-proxy --tail=20

# Open MLflow UI -> experiment "econ-proxy-demo" -> Traces
open http://127.0.0.1:5001

# Tear down when finished
docker compose -f examples/06_mlflow_observability/docker-compose.yml down
```
