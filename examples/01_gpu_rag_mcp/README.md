# Example 01 — Congestion-Priced Local GPU / vLLM RAG Server (MCP)

Wraps an unmodified FastAPI RAG MCP server (`rag_query`) behind `amortia-proxy` (`ghcr.io/amortia/amortia/amortia-proxy:0.2.0`) with **EIP-1559 dynamic pricing**, W3C DID discovery (`/.well-known/did.json`), and `EconomicMCPClient`'s hard budget cap so scarce GPU slots surge automatically under load and malfunctioning LLM retry loops halt cleanly.

## Quickstart (Docker Compose)

```bash
# Optional: set AMORTIA_PROVIDER_KEY to your Base Sepolia key (defaults to local dev key)
docker compose -f examples/01_gpu_rag_mcp/docker-compose.yml up --build

# In a second terminal:
.venv/bin/python examples/01_gpu_rag_mcp/client.py
curl -s http://localhost:8080/econ/status | python3 -m json.tool
```

## Run Locally Without Docker

```bash
# Terminal 1 — Unmodified RAG MCP server
.venv/bin/uvicorn examples.01_gpu_rag_mcp.server:app --port 8000

# Terminal 2 — amortia-proxy sidecar
.venv/bin/amortia-proxy --target http://127.0.0.1:8000 --network base-sepolia --pricing eip1559 --port 8080

# Terminal 3 — Client demo (normal RAG query + runaway retry-storm cutoff)
.venv/bin/python examples/01_gpu_rag_mcp/client.py
```

### Connecting a Live Local vLLM Server
Set `LLM_BASE_URL=http://127.0.0.1:8001/v1` and `LLM_MODEL=<model-id>` on `server.py` to replace the built-in deterministic synthesis stub with live OpenAI-compatible vLLM generation.
