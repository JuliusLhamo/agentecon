# Example 02 — Multi-Provider DeFi Risk-Audit A2A Marketplace

Deploys two competing unmodified A2A risk-audit specialists (`Fast-Premium` using EIP-1559 on `:8080` and `Economy-Batch` using Virtual-AMM on `:8081`), each wrapped by `amortia-proxy`. `MultiProviderA2ARouter` discovers both via `/.well-known/agent.json` and `/.well-known/did.json` (`did:erc8004:...`), filters by minimum on-chain stake, routes by urgency ($\alpha_i$) with automatic congestion failover, cryptographically verifies every signed `X-PAYMENT-RESPONSE` (`SHA-256` `output_hash`), and writes a tamper-evident JSONL ledger verifiable via `amortia-audit verify`.

## Quickstart (Docker Compose)

```bash
docker compose -f examples/02_defi_risk_a2a/docker-compose.yml up --build

# Inspect W3C DID document and sidecar-injected x-econ Agent Card metadata:
curl -s http://localhost:8080/.well-known/did.json | python3 -m json.tool
curl -s http://localhost:8080/.well-known/agent.json | python3 -m json.tool

# Run multi-provider client router (verifies receipts & writes hash-chained audit log):
.venv/bin/python examples/02_defi_risk_a2a/client.py

# Independently verify the resulting hash-chained audit ledger via CLI:
.venv/bin/amortia-audit verify /tmp/defi_risk_a2a_audit.jsonl
```

## Run Locally Without Docker

```bash
# Terminal 1 & 2 — Unmodified A2A specialists
AGENT_TIER=fast AGENT_LATENCY_MS=15 .venv/bin/uvicorn examples.02_defi_risk_a2a.server:app --port 8000
AGENT_TIER=economy AGENT_LATENCY_MS=180 .venv/bin/uvicorn examples.02_defi_risk_a2a.server:app --port 8001

# Terminal 3 & 4 — amortia-proxy sidecars
.venv/bin/amortia-proxy --target http://127.0.0.1:8000 --network base-sepolia --pricing eip1559 --base-fee-wei 250000000000000 --epoch-calls 2 --port 8080
.venv/bin/amortia-proxy --target http://127.0.0.1:8001 --network base-sepolia --pricing amm --base-fee-wei 80000000000000 --port 8081

# Terminal 5 — Client router
.venv/bin/python examples/02_defi_risk_a2a/client.py
```
