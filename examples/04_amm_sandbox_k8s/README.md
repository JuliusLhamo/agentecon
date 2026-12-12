# Example 04 — Virtual-AMM Surge-Priced Code Sandbox Pool (Docker + Kubernetes)

Protects a bounded-slot compute sandbox (`MAX_SLOTS=2`) with `AMORTIA_PRICING=amm` (Constant-Function Virtual AMM). As concurrent bursts deplete virtual capacity reserves, marginal slot prices climb smoothly along the convex $x \cdot y = k$ barrier rather than letting noisy scrapers OOM the host.

## Quickstart (Docker Compose)

```bash
docker compose -f examples/04_amm_sandbox_k8s/docker-compose.yml up --build
.venv/bin/python examples/04_amm_sandbox_k8s/client.py
```

## Deploy to Kubernetes (Pod Sidecar Pattern)

```bash
kubectl create secret generic amortia-proxy-secret \
  --from-literal=provider-key="0x<YOUR_PROVIDER_PRIVATE_KEY>"

kubectl apply -f examples/04_amm_sandbox_k8s/k8s-sidecar.yaml
kubectl port-forward svc/amm-sandbox-econ 8080:8080
curl -s http://localhost:8080/healthz
```

> **Next Step:** This manifest can be templated directly into a reusable Helm chart (`charts/amortia-proxy/`) with configurable `pricingMode`, `network`, `resources`, and `HorizontalPodAutoscaler` values.
