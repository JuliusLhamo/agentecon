# Example 03 — Pay-Per-Query Data MCP Gateway (SQLite + Optional ClickHouse)

Turns a read-only database or analytics warehouse into a **pay-per-query MCP API** with free schema discovery (`tools/list`), row-metered 0-RTT EIP-712 micro-queries (`tools/call`), and a periodic `batch-settler` sidecar calling `POST /admin/settle` to amortize hundreds of queries into one L2 transaction.

- **Out-of-the-box mode:** Runs on an embedded in-memory SQLite database seeded with sample market & gas regime records.
- **ClickHouse mode:** Set `CLICKHOUSE_URL` (+ optional `CLICKHOUSE_USER` / `CLICKHOUSE_PASSWORD`) to serve strictly parameterized `readonly=1` queries directly from a ClickHouse instance.

## Quickstart (Docker Compose)

```bash
docker compose -f examples/03_pay_per_query_data_mcp/docker-compose.yml up --build

# Run free discovery + 3 row-metered micro-queries on one cumulative channel:
python examples/03_pay_per_query_data_mcp/client.py
```

## Connecting a Read-Only ClickHouse Instance

```bash
CLICKHOUSE_URL="http://127.0.0.1:8123" \
CLICKHOUSE_USER="<USER>" \
CLICKHOUSE_PASSWORD="<PASS>" \
uvicorn examples.03_pay_per_query_data_mcp.server:app --port 8000

# Wrap with amortia-proxy:
amortia-proxy --target http://127.0.0.1:8000 --network base-sepolia --base-fee-wei 10000000000000 --port 8080
```
