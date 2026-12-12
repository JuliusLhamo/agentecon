# Amortia Cloud — Enterprise Control Plane

The open-source **Apache-2.0** runtime (`amortia-proxy`, `econ_router`, `amortia-audit`, `amortia-settler`) gives you full single-agent and sidecar protection with zero lock-in.

**Amortia Cloud** is the managed multi-tenant **Spend Firewall, Emergency Kill-Switch, and Cryptographic WORM Audit Vault** built for teams operating fleets of autonomous MCP and A2A agents in regulated or production environments.

[Sign In to Amortia Cloud](https://app.amortia.cloud/){ .md-button .md-button--primary }
[Book a Live Control-Plane Demo](https://cal.com/amortia-julius-landes/amortia-demo){ .md-button }
[Contact Engineering](mailto:julius.landes@amortia.cloud){ .md-button }

---

## Open-Source Core vs. Amortia Cloud

| Capability | Open-Source Core (`Apache-2.0`) | Amortia Cloud (Managed / Enterprise) |
| :--- | :--- | :--- |
| **HTTP 402 Dynamic Pricing (`eip1559` / `amm`)** | Included | Included |
| **W3C DID Identity (`did:erc8004`) & Agent Cards** | Included | Included + Org-Wide DID Allowlists |
| **Per-Session Client Budget Caps (`budget_wei`)** | Included | Centralized Daily Org & Agent USD Caps |
| **Emergency Kill-Switch (Per-Agent & Global Pause)** | — | **Included** (sub-millisecond `POST /api/v1/kill-switch/all`) |
| **Gateway `ForwardAuth` / `ext_authz` Hook** | — | **Included** (Traefik, NGINX, Envoy/Istio, Kong, LiteLLM) |
| **WORM Cryptographic Audit Vault** | Local JSONL (`amortia-audit`) | **Multi-Tenant Hash-Chained Vault** + Live EIP-191 Verification |
| **Compliance Exports (EU AI Act / FINMA / SOC2)** | — | **1-Click Signed JSON Bundle & Finance CSV Export** |
| **Incident Alerting (Slack & PagerDuty v2)** | Prometheus Alertmanager rules | **Native Block Kit & PagerDuty Webhook Dispatcher** |
| **Zero-Crypto Enterprise Billing** | Base L2 ETH / USDC | **Stripe Billing Meter Events** + Base L2 USDC |
| **Multi-Tenant Control Plane UI** | Grafana Dashboard JSON | **Dedicated Web Console** (Policy CRUD, Live Feed, Proof Inspector) |

---

## Key Enterprise Capabilities

### 1. Sub-Millisecond Spend Firewall & Global Kill-Switch
Evaluate every outbound agent tool or A2A call against centralized organization policies before a payment voucher or API call is dispatched:
- **Per-agent daily USD ceilings** (`BLOCK_BUDGET_CAP` → HTTP `402`)
- **Pinned `did:erc8004` allowlists** (`BLOCK_DID_NOT_ALLOWED` → HTTP `403`)
- **Instant per-agent or global emergency kill-switch** (`BLOCK_KILL_SWITCH` → HTTP `429`)

### 2. Connect Any Open-Source Sidecar or Gateway in 30 Seconds

Connect any running `amortia-proxy`, `wrap_fastmcp()` server, or `EconomicMCPClient` to **Amortia Cloud** using a scoped Organization API Key (`amk_live_...`)—zero upstream code changes:

=== "Amortia Sidecar (`amortia-proxy`)"

    ```bash
    export ECON_CLOUD_URL="https://app.amortia.cloud"
    export ECON_CLOUD_API_KEY="amk_live_YOUR_SCOPED_KEY"
    export ECON_CLOUD_AGENT_ID="defi-risk-orchestrator"
    export ECON_CLOUD_FAIL_MODE="closed"   # "closed" (block on outage) or "open"

    amortia-proxy --target http://127.0.0.1:8000 --network base-sepolia --port 8080
    ```

    Every paid call evaluates `POST /api/v1/authorize` before touching upstream compute (obeying your live Kill-Switch and daily USD caps) and ships the provider-signed EIP-191 receipt straight into your WORM Audit Vault.

=== "Traefik ForwardAuth"

    ```yaml
    http:
      middlewares:
        amortia-firewall:
          forwardAuth:
            address: "https://app.amortia.cloud/api/v1/ext-authz"
            trustForwardHeader: true
            authRequestHeaders:
              - "Authorization"          # Bearer amk_live_...
              - "X-Agent-Id"
              - "X-Provider-Did"
              - "X-Estimated-Cost-Usd"
            authResponseHeaders:
              - "X-Amortia-Decision"
              - "X-Amortia-Remaining-Budget-Usd"
    ```

=== "NGINX `auth_request`"

    ```nginx
    location /mcp {
        auth_request /_amortia_auth;
        proxy_pass http://upstream_mcp:8000;
    }

    location = /_amortia_auth {
        internal;
        proxy_pass https://app.amortia.cloud/api/v1/ext-authz;
        proxy_pass_request_body off;
        proxy_set_header Content-Length "";
        proxy_set_header Authorization "Bearer amk_live_YOUR_SCOPED_KEY";
        proxy_set_header X-Agent-Id $http_x_agent_id;
        proxy_set_header X-Original-URI $request_uri;
    }
    ```

### 3. Regulator-Ready WORM Audit Vault
Every verified `X-PAYMENT-RESPONSE` receipt ingested by `POST /api/v1/ingest/audit` is cryptographically verified via EIP-191 and sealed into a tenant-isolated, append-only `SHA-256` hash chain (`prev_vault_hash` → `vault_hash`).
- Inspect full cryptographic proofs (`output_hash`, `provider_address`, `receipt_signature`) in the console.
- Export structured compliance bundles (`EU-AI-Act-Art12`, `FINMA-Audit-Trail`, `SOC2-CC7.2`) in **JSON** or **CSV** at any time.

### 4. Zero-Crypto Fiat Billing + Real-Time Alerting
- **Stripe Billing Meter Events:** Automatically convert verified sub-cent agent usage into idempotent Stripe meter events (`1 unit = $0.0001`) so teams can bill internal departments or B2B customers in USD/CHF with zero crypto custody.
- **Slack & PagerDuty v2:** Instant structured alerts whenever a budget cap, untrusted DID, or emergency kill-switch fires.

---

## Interested in Early Access or a Self-Hosted Enterprise Pilot?

- **Book a 15-minute live walkthrough:** [cal.com/amortia-julius-landes/amortia-demo](https://cal.com/amortia-julius-landes/amortia-demo)
- **Email:** [julius.landes@amortia.cloud](mailto:julius.landes@amortia.cloud)
