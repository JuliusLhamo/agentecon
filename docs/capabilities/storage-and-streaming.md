# Durable Storage & SSE Streaming

Production sidecars must survive container restarts without losing unsettled EIP-712 vouchers, and must meter real-time streaming responses without buffering entire LLM outputs in memory.

---

## 1. Durable Voucher Persistence (`AMORTIA_STORAGE_URL`)

`amortia.core.storage` implements a `VoucherStore` abstraction with three backends configured via `--storage-url` / `AMORTIA_STORAGE_URL`:

| Backend | URL Format | Best For | Notes |
| :--- | :--- | :--- | :--- |
| **In-Memory** | `memory://` *(default)* | Ephemeral dev, unit tests, zero-crypto firewalls | Fast `RLock`-protected dict; state resets on container restart. |
| **SQLite WAL** | `sqlite:///./data/vouchers.db` or `sqlite:////data/vouchers.db` | Single-replica Docker Compose & Pod sidecars | Zero extra dependencies; WAL mode for concurrent reads/writes; mount a persistent volume at `/data`. |
| **PostgreSQL** | `postgresql://user:pass@host:5432/amortia` | Multi-replica Kubernetes deployments (`HPA >= 2`) | Requires `pip install "amortia[postgres]"` (`psycopg[binary]>=3.2.0`); shares live channel state across replicas. |

### Safe `uint256` Serialization

Both SQLite and PostgreSQL schemas store wei / token balances (`cumulative_authorized`, `max_call_cost`, `cumulative_metered_wei`, `last_settled_wei`, `channel_id`) as `TEXT` columns rather than signed 64-bit integers. This prevents integer overflow when cumulative channel values exceed `2^63 - 1` (~9.22 ETH).

### Restart Recovery

On startup, `EconProxyState` automatically hydrates all persisted `ChannelLedgerRecord` rows from the configured store into memory, restoring exact `nonce`, `cumulative_metered_wei`, `last_settled_wei`, and latest signed vouchers so pending revenue is never lost during rolling deployments.

---

## 2. Server-Sent Events (SSE) Streaming Metering

Both MCP Streamable HTTP (`text/event-stream`) and A2A streaming (`message/stream`) return incremental SSE chunks rather than a single JSON body.

When `amortia-proxy` detects an upstream `text/event-stream` response:

1. **Pre-Authorization:** Validates the client's `X-PAYMENT` EIP-712 voucher headroom before opening the upstream stream.
2. **Real-Time Passthrough:** Yields each SSE chunk directly to the client as it arrives (zero full-response buffering latency).
3. **Live Token Metering:** Counts streamed output tokens/events incrementally as frames pass through the proxy.
4. **Finalization & Persistence:** Upon stream completion, calculates final `actual_cost_wei`, advances the pricing controller (`eip1559` or `amm`), updates Prometheus counters/histograms, and persists the updated `ChannelLedgerRecord` to `VoucherStore`.

!!! note "Multi-Replica Kubernetes Deployments"
    When running `replicaCount > 1` or enabling `autoscaling` in Kubernetes, configure `AMORTIA_STORAGE_URL` to a shared **PostgreSQL** instance so any replica can validate incoming client nonces and settle the full channel ledger cleanly.
