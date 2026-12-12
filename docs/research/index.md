# Research & Empirical Benchmarks

All reproducible benchmarks, pinned Base Mainnet datasets, interactive HTML articles, and downloadable LaTeX PDF papers are being organized into a dedicated public repository (**`amortia/amortia-research`** — *opening soon*) to keep the core `amortia` runtime lean and dependency-light.

Browse the full visual showcase on **[amortia.cloud/research.html](https://amortia.cloud/research.html)**.

---

## Core Empirical Results *(Technical Notes — HTML & PDF)*

| Study | Scope & Dataset | Measured Outcome | Status |
| :--- | :--- | :--- | :--- |
| **L2 Batch Gas Amortization** | Live Base Sepolia (`EscrowBatchSettlement.sol`, ETH & USDC) | **$1{,}130.4\times$ gas cut** ($78.85$ L2 gas/call at $7{,}500$ calls/tx; $\$2.93$/1M calls); $\mathcal{O}(1)$ claims ($37{,}478$ gas) | [Read HTML](https://amortia.cloud/research/l2-gas-amortization.html) · [PDF Paper](https://amortia.cloud/research/papers/amortia-l2-gas-amortization.pdf) |
| **Causal Guarded-DP Optimal Stopping** | $57{,}600$ real Base Mainnet blocks (`eth_feeHistory`, incl. 29.50 gwei surge) | **$+6.14\%$** Burst · **$+8.14\%$** Surge (+24.1 pp) · **$+13.39\%$** Shift (vs. $-15.94\%$ naive online DP) | [Read HTML](https://amortia.cloud/research/guarded-dp-stopping.html) · [PDF Paper](https://amortia.cloud/research/papers/amortia-guarded-dp-stopping.pdf) |
| **LLM Retry-Storm Containment** | 7 live Apple Silicon `vllm-metal` models (`1.5B`–`14.8B`, 4 families) | **$23.9\times$–$31.2\times$** spend cut · **$0.47\%$** proxy overhead @ 14.8B · **$100\%$** urgency routing | [Read HTML](https://amortia.cloud/research/llm-retry-containment.html) · [PDF Paper](https://amortia.cloud/research/papers/amortia-llm-retry-containment.pdf) |
| **Stablecoin Denomination & Depeg Risk** | $276{,}937$ live Uniswap V2 `Sync` events across 4 crises | **USDC $20.9\times$ safer** ($-4.73\%$ SVB worst haircut vs. $-98.93\%$ `WLUNA/WETH`; $94.69\%$ eff.) | [Read HTML](https://amortia.cloud/research/usdc-depeg-solvency.html) · [PDF Paper](https://amortia.cloud/research/papers/amortia-usdc-depeg-solvency.pdf) |

---

## Upcoming `amortia-research` Benchmarks *(v0.4.0+ Engines)*

- **Tail-Latency PID vs. Call-Count EIP-1559 (`latency_pid`):** Heavy-tailed reasoning + RAG workloads measuring $\mathrm{p95}_t \le L^*$ SLA tracking and anti-windup stability. *(Coming Soon)*
- **Priority SLA Lanes (`priority_lanes` + `AsyncPriorityGate`):** Tail-latency isolation between `urgent`, `standard`, and `economy` lanes under saturated multi-agent fleets. *(Coming Soon)*
- **Outcome-Conditional Billing & SLA Slashing (`outcome`):** Zero-cost breach settlement paired with `StakeSlashingAdapter.sol` under injected timeouts and schema faults. *(Coming Soon)*
- **Base Mainnet USDC & ERC-4337 / ERC-1271 Signers:** End-to-end gas & paymaster benchmarks for smart-wallet agent accounts. *(Coming Soon)*

---

## Collaborations & Preprints

For early review copies, reproducible benchmark collaboration, or running the evaluation harness against your own MCP/A2A agent fleet, contact **[julius.landes@amortia.cloud](mailto:julius.landes@amortia.cloud)**.
