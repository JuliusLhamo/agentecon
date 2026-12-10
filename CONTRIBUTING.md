# Contributing to AgentEcon (`a2a-mcp-econ`)

Thank you for your interest in contributing to **AgentEcon**! We welcome bug reports, documentation improvements, adapter blueprints, smart-contract hardening, and core middleware enhancements.

> **Branch Policy:** The `thesis-v1` branch and `v1.0.0-thesis` tag are frozen snapshots matching the University of Zurich (UZH) MSc thesis and arXiv preprint. All new feature development and pull requests target **`main`**.

---

## Development Setup

```bash
git clone https://github.com/JuliusLhamo/a2a-mcp-econ.git
cd a2a-mcp-econ
python3 -m venv .venv
.venv/bin/pip install -e ".[dev,observability,analysis]"
```

If you are working on the Solidity Layer-2 settlement contracts, install [Foundry](https://book.getfoundry.sh/):

```bash
cd contracts && forge test -vv
```

---

## Codebase Map

| Directory | Responsibility |
| :--- | :--- |
| `packages/econ_core/` | Shared primitives: EIP-1559 & Virtual-AMM controllers (`pricing.py`), W3C `did:erc8004` resolver (`identity.py`), EIP-712 cumulative vouchers & receipt verification (`vouchers.py`), hash-chained audit ledger + `econ-audit` CLI (`audit.py`). |
| `packages/econ_proxy/` | Non-invasive FastAPI HTTP reverse proxy wrapping unmodified MCP/A2A servers (`/.well-known/did.json`, `/.well-known/agent.json`, HTTP `402` quotes, OpenTelemetry tracing, `POST /admin/settle`). |
| `packages/econ_router/` | Client SDK (`EconomicMCPClient`, `MultiProviderA2ARouter`, urgency-weighted routing, hard-budget circuit breaker, receipt verifier). |
| `contracts/` | Solidity `0.8.26` L2 contracts (`MockERC8004Registry.sol`, `EscrowBatchSettlement.sol`, `StakeSlashingAdapter.sol`) and Foundry unit + 256-run fuzz tests. |
| `examples/` | Seven runnable end-to-end application blueprints (`01`..`07`). |
| `charts/` & `deploy/` | Helm v3 chart, Kubernetes sidecar YAML, and Docker Compose manifests. |
| `simulator/` & `benchmarks/` | Pure Layer-2 optimal stopping (`stopping.py`), Base Mainnet trace replay, and reproducible benchmark harnesses. |

---

## Quality Checklist Before Opening a PR

Run the full lint, Python test, and Solidity test suite locally:

```bash
.venv/bin/ruff check packages examples simulator benchmarks tests
.venv/bin/pytest -q -k "not on_anvil"
cd contracts && forge test -vv
```

Please ensure every pull request:
1. Keeps changes scoped and includes unit/integration tests for new behavior.
2. Preserves **zero-modification compatibility** with upstream MCP and A2A servers.
3. Preserves strict **Layer-2-only** settlement assumptions (`l1_gas_gwei = 0.0` in L2 benchmarks) and EIP-1559 stability guardrails ($\delta \le 0.25$).
4. Never commits private keys, RPC API keys, or `.env` files.

---

## Licensing

By contributing to `a2a-mcp-econ`, you agree that your contributions will be licensed under the [Apache License 2.0](LICENSE).
