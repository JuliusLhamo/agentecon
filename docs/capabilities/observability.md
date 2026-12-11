# Prometheus, Grafana & MLflow 3 Observability

Amortia exposes standard open-source observability primitives out of the box—so you plug it directly into your existing SRE and GenAI monitoring stack instead of adopting a proprietary dashboard.

---

## 1. Native Prometheus Endpoint (`GET /metrics`)

`econ_proxy.metrics.ProxyMetricsRegistry` renders zero-dependency OpenMetrics text output at `GET /metrics`:

| Metric | Type | Labels | Description |
| :--- | :--- | :--- | :--- |
| `agentecon_proxy_requests_total` | Counter | `path`, `method`, `status_code`, `result` | Total paid and HTTP `402` challenge requests handled |
| `agentecon_proxy_metered_wei_total` | Counter | `pricing_mode`, `settlement_token` | Cumulative metered base units billed |
| `agentecon_proxy_output_tokens_total` | Counter | `path` | Cumulative metered output tokens across JSON & SSE |
| `agentecon_proxy_overhead_ms` | Histogram | `le` (`1..500 ms`) | Sidecar signature verification & receipt-signing overhead |
| `agentecon_proxy_upstream_latency_ms` | Histogram | `le` (`10..10000 ms`) | Upstream MCP/A2A execution latency |
| `agentecon_proxy_settlements_total` | Counter | `status` | Total Base L2 `settleBatch` attempts by outcome |
| `agentecon_proxy_settlement_gas_used_total` | Counter | — | Cumulative L2 gas consumed by batch settlement |
| `agentecon_proxy_unit_price_wei` | Gauge | `pricing_mode`, `settlement_token` | Live dynamic unit price |
| `agentecon_proxy_utilization` | Gauge | `pricing_mode`, `settlement_token` | Calls observed in the current pricing epoch |
| `agentecon_proxy_epoch` | Gauge | `pricing_mode`, `settlement_token` | Current EIP-1559 epoch index |
| `agentecon_proxy_active_channels` | Gauge | — | Number of active cumulative payment channels |
| `agentecon_proxy_total_metered_wei` | Gauge | — | Total metered amount across active channels |
| `agentecon_proxy_total_settled_wei` | Gauge | — | Total settled amount across active channels |
| `agentecon_proxy_unsettled_wei` | Gauge | — | Unsettled cumulative balance awaiting Base L2 flush |

---

## 2. Auto-Provisioned Prometheus & Grafana Stack

Launch a pre-configured Prometheus v3 + Grafana 11 stack scraping your local `amortia-proxy` (`:8080`) with auto-provisioned dashboards and alert rules:

```bash
docker compose -f deploy/observability/docker-compose.observability.yml up -d
```

- **Prometheus:** `http://localhost:9090`
- **Grafana Dashboard:** `http://localhost:3000/d/agentecon-proxy-overview` (auto-provisioned from `deploy/observability/grafana-dashboard.json`)

### Built-In Prometheus Alert Rules (`deploy/observability/prometheus-alerts.yml`)

| Alert | Severity | Trigger Condition |
| :--- | :--- | :--- |
| `AgentEconHighProxyOverheadP95` | `warning` | Sidecar p95 overhead `> 100 ms` for 5m |
| `AgentEconFrequent402Rejections` | `warning` | HTTP `402` ratio `> 50%` over 5m (stale quotes or retry storm) |
| `AgentEconUnsettledBalanceHigh` | `warning` | `agentecon_proxy_unsettled_wei > 0.5 ETH` equivalent for 15m |
| `AgentEconSettlementRevert` | `critical` | Any Base L2 `settleBatch` transaction reverted in last 15m |

### Kubernetes Scraping

The Helm chart (`charts/econ-proxy`) adds `prometheus.io/scrape: "true"`, `prometheus.io/path: "/metrics"`, and `prometheus.io/port: "8080"` pod annotations by default, and includes an optional Prometheus Operator `ServiceMonitor` CRD (`--set observability.serviceMonitor.enabled=true`).

---

## 3. OpenTelemetry & MLflow 3 GenAI Tracing

Install the observability extras (`pip install "amortia[observability,mlflow]"`)—already pre-installed in the official Docker image—and point `amortia-proxy` at any MLflow 3.6+ server or OTLP/HTTP collector (Grafana Tempo, Jaeger, Langfuse, Datadog):

```bash
amortia-proxy \
  --target http://127.0.0.1:8000 \
  --mlflow-tracking-uri http://127.0.0.1:5001 \
  --mlflow-experiment amortia-prod \
  --log-format json
```

Or target a generic OTLP/HTTP endpoint directly:

```bash
export ECON_OTLP_ENDPOINT="http://otel-collector.monitoring.svc.cluster.local:4318/v1/traces"
export ECON_LOG_FORMAT="json"
```

Each traced request preserves W3C `traceparent` context propagation and annotates spans with `pricing_mode`, `unit_price_wei`, `metered_units`, `output_tokens`, `actual_cost_wei`, `channel_id`, `output_hash`, and `upstream_ms`.

See `examples/06_mlflow_observability/` for a complete Docker Compose stack with MLflow 3 UI on `:5001`.
