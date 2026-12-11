# Kubernetes Sidecars & Helm Chart

Amortia ships a production **Helm v3 chart** (`charts/econ-proxy`, published to GHCR OCI at `oci://ghcr.io/amortia/amortia/charts/econ-proxy`) and a standalone raw Kubernetes manifest (`deploy/k8s-sidecar.yaml`).

---

## 1. Two Supported Topologies

```mermaid
flowchart TB
    subgraph T1["Topology 1: Standalone Gateway (Default)"]
        direction LR
        S1["K8s Service (:8080)"] --> P1["Pod: econ-proxy"]
        P1 -- "Cluster DNS<br/>econ.target" --> S2["Existing Internal Service (:8000)"]
        S2 --> U1["Existing MCP/A2A Deployment"]
    end

    subgraph T2["Topology 2: Co-Located Pod Sidecar (upstreamSidecar.enabled=true)"]
        direction LR
        S3["K8s Service (:8080)"] --> P2
        subgraph P2["Single Pod (Shared Loopback)"]
            EP["econ-proxy (:8080)<br/>UID 10001 · readOnlyRootFS"] -- "http://127.0.0.1:8000" --> UP["upstream-agent (:8000)<br/>Not exposed by Service"]
        end
    end
```

| Topology | When to Choose | Network Hop | Upstream Changes |
| :--- | :--- | :--- | :--- |
| **Standalone Gateway** (`upstreamSidecar.enabled=false`) | Wrapping an already-deployed MCP/A2A `Service` without touching its `Deployment` manifest | 1 internal ClusterIP hop | Zero |
| **Co-Located Pod Sidecar** (`upstreamSidecar.enabled=true`) | Strict payment-bypass isolation & sub-millisecond loopback forwarding (`127.0.0.1:8000`) | Zero (Pod loopback) | Zero (your container image runs side-by-side) |

---

## 2. Installing with Helm v3 (OCI Registry or Local Chart)

### Step 1: Create the Provider Key Secret

Never pass raw private keys via `--set` on shared clusters; bind an existing Kubernetes Secret instead:

```bash
kubectl create secret generic econ-proxy-secret \
  --from-literal=provider-key="0x<YOUR_FUNDED_PROVIDER_PRIVATE_KEY>"
```

### Step 2: Deploy Your Chosen Preset

=== "Co-Located Pod Sidecar + Base Sepolia + HPA + CronJob"

    Uses `charts/econ-proxy/values-base-sepolia.yaml` (`replicaCount: 2`, `upstreamSidecar.enabled: true`, `settlementCronJob.enabled: true`, HPA `2..8`, PDB `minAvailable: 1`):

    ```bash
    helm upgrade --install my-mcp-econ \
      oci://ghcr.io/amortia/amortia/charts/econ-proxy \
      --version 0.1.2 \
      -f charts/econ-proxy/values-base-sepolia.yaml \
      --set upstreamSidecar.image.repository=ghcr.io/your-org/your-mcp-server \
      --set upstreamSidecar.image.tag=v1.0.0
    ```

=== "Standalone Gateway (Wrap Existing Service)"

    ```bash
    helm upgrade --install my-mcp-econ \
      oci://ghcr.io/amortia/amortia/charts/econ-proxy \
      --version 0.1.2 \
      --set econ.target=http://my-mcp-server.default.svc.cluster.local:8000 \
      --set econ.network=base-sepolia \
      --set econ.pricing=eip1559 \
      --set secret.existingSecret=econ-proxy-secret
    ```

=== "Zero-Crypto Enterprise Budget Firewall"

    Uses `charts/econ-proxy/values-enterprise-firewall.yaml` (`network: anvil`, `settlementCronJob.enabled: false`, `podDisruptionBudget.enabled: true`):

    ```bash
    helm upgrade --install corp-mcp-guard \
      oci://ghcr.io/amortia/amortia/charts/econ-proxy \
      --version 0.1.2 \
      -f charts/econ-proxy/values-enterprise-firewall.yaml \
      --set econ.target=http://warehouse-mcp.data.svc.cluster.local:8000
    ```

---

## 3. Raw Kubernetes Sidecar Manifest (`deploy/k8s-sidecar.yaml`)

If you prefer plain Kubernetes YAML / Kustomize / Argo CD without Helm, apply `deploy/k8s-sidecar.yaml` directly:

```bash
kubectl create secret generic econ-proxy-secret \
  --from-literal=provider-key="0x<YOUR_PROVIDER_PRIVATE_KEY>"

kubectl apply -f deploy/k8s-sidecar.yaml
```

Key hardened defaults included in `deploy/k8s-sidecar.yaml`:
- `ECON_TARGET=http://127.0.0.1:8000` (loopback sidecar; only port `8080` is mapped by the `Service`).
- `securityContext`: `runAsNonRoot: true`, `runAsUser: 10001`, `allowPrivilegeEscalation: false`, `readOnlyRootFilesystem: true`, `capabilities.drop: ["ALL"]`.
- `livenessProbe` & `readinessProbe` on `GET /healthz`.
- Lightweight resource footprint: `requests: 50m CPU / 128Mi RAM`, `limits: 250m CPU / 256Mi RAM`.

---

## 4. Helm Values Reference (`charts/econ-proxy/values.yaml`)

| Key | Default | Description |
| :--- | :--- | :--- |
| `replicaCount` | `1` | Number of `econ-proxy` Pods |
| `image.repository` | `ghcr.io/amortia/amortia/econ-proxy` | Container image repository |
| `image.tag` | `""` *(defaults to `appVersion` `0.1.2`)* | Container image tag override |
| `econ.target` | `http://my-mcp-server:8000` | Upstream Service URL (overridden to `127.0.0.1:<port>` when `upstreamSidecar.enabled=true`) |
| `econ.network` | `base-sepolia` | Preset: `base-sepolia`, `base-mainnet`, or `anvil` |
| `econ.pricing` | `eip1559` | Pricing engine: `eip1559` or `amm` |
| `econ.baseFeeWei` | `"100000000000000"` | Initial per-unit price in wei or token micro-units |
| `econ.maxCapacity` / `econ.epochCalls` | `"8.0"` / `"4"` | Capacity per epoch and calls per adjustment window |
| `econ.agentId` | `"1"` | ERC-8004 agent ID |
| `secret.existingSecret` / `existingSecretKey` | `""` / `"provider-key"` | Pre-created K8s Secret for `ECON_PROVIDER_KEY` |
| `upstreamSidecar.enabled` | `false` | Run your upstream MCP/A2A container inside the same Pod |
| `upstreamSidecar.port` | `8000` | Pod-local port your upstream container listens on |
| `settlementCronJob.enabled` | `false` | Deploy a K8s `CronJob` triggering `POST /admin/settle` |
| `settlementCronJob.schedule` | `"*/15 * * * *"` | Cron schedule for batch settlement |
| `observability.logFormat` | `"json"` | Structured audit log format (`json` or `text`) |
| `observability.mlflowTrackingUri` | `""` | MLflow 3.6+ server URI for native OTLP trace export |
| `observability.otlpEndpoint` | `""` | Explicit OTLP/HTTP endpoint (Grafana Tempo, Jaeger, Datadog) |
| `observability.serviceMonitor.enabled` | `false` | Create Prometheus Operator `ServiceMonitor` CRD |
| `autoscaling.enabled` | `false` | Enable `HorizontalPodAutoscaler` (`autoscaling/v2`) |
| `podDisruptionBudget.enabled` | `false` | Enable `PodDisruptionBudget` (`minAvailable: 1`) |
| `ingress.enabled` | `false` | Enable Kubernetes `Ingress` |

---

## 5. Production Hardening on Kubernetes

!!! danger "Block External Access to `/admin/settle`"
    Never expose `POST /admin/settle` through a public Ingress. Restrict it at your Ingress controller (for example with NGINX annotations) or with a Kubernetes `NetworkPolicy` allowing only the settlement `CronJob` / `amortia-settler` Pod to call `/admin/settle`:

    ```yaml
    ingress:
      enabled: true
      className: nginx
      annotations:
        nginx.ingress.kubernetes.io/configuration-snippet: |
          location = /admin/settle { return 403; }
    ```

### Scheduled Settlement Options
- **Simple fixed cadence:** Enable `settlementCronJob.enabled=true` in Helm (`*/15 * * * *`).
- **Gas-aware optimal stopping:** Run `amortia-settler --once` inside a Kubernetes `CronJob` (or as a dedicated single-replica `Deployment`) so settlement automatically defers through transient Base L2 fee spikes.

### Local Chart Validation

```bash
helm lint --strict charts/econ-proxy
helm template demo charts/econ-proxy -f charts/econ-proxy/values-base-sepolia.yaml
helm template corp charts/econ-proxy -f charts/econ-proxy/values-enterprise-firewall.yaml
```
