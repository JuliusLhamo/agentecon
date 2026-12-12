# Example 05 — Internal Enterprise Agent Budget Firewall (Zero-Crypto Mode)

Uses `amortia-proxy` with `AMORTIA_NETWORK=anvil` (pure off-chain EIP-712 accounting, **zero blockchain transactions or wallet funding**) as an internal chargeback and runaway-retry-storm shield in front of expensive company MCP tools (e.g., BigQuery, Snowflake, CI runners).

## Quickstart (Docker Compose)

```bash
docker compose -f examples/05_enterprise_budget_firewall/docker-compose.yml up --build
.venv/bin/python examples/05_enterprise_budget_firewall/client.py
```

## Run Locally Without Docker

```bash
# Terminal 1 — Unmodified internal warehouse MCP server
.venv/bin/uvicorn examples.05_enterprise_budget_firewall.server:app --port 8000

# Terminal 2 — Off-chain budget firewall sidecar
.venv/bin/amortia-proxy --target http://127.0.0.1:8000 --network anvil --pricing eip1559 --epoch-calls 2 --port 8080

# Terminal 3 — Watch hard budget cap halt the runaway agent loop
.venv/bin/python examples/05_enterprise_budget_firewall/client.py
```
