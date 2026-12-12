"""Tests for structured JSON/text audit logging and OpenTelemetry/MLflow 3 tracing."""

from __future__ import annotations

import contextlib
import json
import logging
import pathlib
from typing import Any

import httpx
import pytest
import yaml

from amortia.proxy.app import EconProxyState, create_proxy_app
from amortia.proxy.cli import build_app_from_args
from amortia.proxy.telemetry import (
    ProxyTelemetry,
    TelemetryConfig,
    resolve_mlflow_experiment_id,
)
from amortia.router.client import EconomicMCPClient
from examples.mcp_tool_server.server import create_mcp_server

PROVIDER_PK = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"
CLIENT_PK = "0x59c6995e998f97a5a0044966f0945389dc9e86dae88c7a8412f4603b6b78690d"
BASE_SEPOLIA_ESCROW = "0x82120fFb9F3e073Cc34e7829E2a59295313D9417"


class _RecordingSpan:
    def __init__(self, name: str) -> None:
        self.name = name
        self.attributes: dict[str, Any] = {}

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value

    def set_attributes(self, attributes: dict[str, Any]) -> None:
        self.attributes.update(attributes)


class _RecordingTracer:
    def __init__(self) -> None:
        self.spans: list[_RecordingSpan] = []

    @contextlib.contextmanager
    def start_as_current_span(self, name: str, **kwargs: Any):
        span = _RecordingSpan(name)
        self.spans.append(span)
        yield span


def test_resolve_mlflow_experiment_id_existing_and_create() -> None:
    def _existing_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/2.0/mlflow/experiments/get-by-name"
        return httpx.Response(200, json={"experiment": {"experiment_id": "42"}})

    exp_id = resolve_mlflow_experiment_id(
        "http://mlflow.local:5000",
        "amortia-proxy",
        transport=httpx.MockTransport(_existing_handler),
    )
    assert exp_id == "42"

    def _create_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/get-by-name"):
            return httpx.Response(404, json={"error_code": "RESOURCE_DOES_NOT_EXIST"})
        assert request.url.path.endswith("/create")
        return httpx.Response(200, json={"experiment_id": "99"})

    created_id = resolve_mlflow_experiment_id(
        "http://mlflow.local:5000",
        "new-exp",
        transport=httpx.MockTransport(_create_handler),
    )
    assert created_id == "99"


@pytest.mark.asyncio
async def test_proxy_emits_structured_json_logs_and_genai_spans(caplog: pytest.LogCaptureFixture) -> None:
    tracer = _RecordingTracer()
    telemetry = ProxyTelemetry(TelemetryConfig(log_format="json"), tracer=tracer)

    state = EconProxyState(
        upstream_url="http://upstream.local",
        provider_private_key=PROVIDER_PK,
        settlement_contract=BASE_SEPOLIA_ESCROW,
        chain_id=84532,
        pricing_mode="eip1559",
        initial_unit_price_wei=10**14,
    )
    proxy_app = create_proxy_app(
        state,
        upstream_transport=httpx.ASGITransport(app=create_mcp_server()),
        telemetry=telemetry,
    )

    audit_logger = logging.getLogger("amortia.proxy.audit")
    old_propagate = audit_logger.propagate
    audit_logger.propagate = True
    try:
        with caplog.at_level(logging.INFO, logger="amortia.proxy.audit"):
            client = EconomicMCPClient(
                CLIENT_PK,
                budget_wei=5 * 10**15,
                max_units_per_call=10,
                transport=httpx.ASGITransport(app=proxy_app),
            )
            resp, receipt = await client.call_tool(
                "http://proxy.local",
                "compute_digest",
                {"text": "hello mlflow tracing"},
            )
            assert "result" in resp
            assert receipt.actual_cost > 0
    finally:
        audit_logger.propagate = old_propagate

    # Verify structured JSON logs emitted for both 402 quote and paid completion
    parsed_logs = [json.loads(rec.getMessage()) for rec in caplog.records if rec.name == "amortia.proxy.audit"]
    events = [entry["event"] for entry in parsed_logs]
    assert "x402_quote_issued" in events
    assert "paid_call_completed" in events
    paid_log = next(e for e in parsed_logs if e["event"] == "paid_call_completed")
    assert paid_log["tool"] == "compute_digest"
    assert paid_log["actual_cost_wei"] == receipt.actual_cost
    assert paid_log["output_tokens"] >= 10

    # Verify parent + child GenAI / economic spans recorded
    span_names = [s.name for s in tracer.spans]
    assert "amortia.proxy.mcp.tools_call" in span_names
    assert "amortia.proxy.x402.verify" in span_names
    assert "amortia.proxy.upstream.forward" in span_names
    assert "amortia.proxy.receipt.sign" in span_names

    completed_roots = [
        s for s in tracer.spans if s.name == "amortia.proxy.mcp.tools_call" and s.attributes.get("http.status_code") == 200
    ]
    assert len(completed_roots) == 1
    attrs = completed_roots[0].attributes
    assert attrs["mlflow.spanType"] == "TOOL"
    assert attrs["econ.actual_cost_wei"] == receipt.actual_cost
    assert attrs["gen_ai.usage.output_tokens"] >= 10


def test_cli_parses_mlflow_and_log_format_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AMORTIA_TARGET", "http://127.0.0.1:8000")
    monkeypatch.setenv("AMORTIA_NETWORK", "base-sepolia")
    monkeypatch.setenv("AMORTIA_LOG_FORMAT", "json")
    monkeypatch.setenv("AMORTIA_MLFLOW_EXPERIMENT", "thesis-live")
    monkeypatch.delenv("AMORTIA_MLFLOW_TRACKING_URI", raising=False)
    monkeypatch.delenv("AMORTIA_OTLP_ENDPOINT", raising=False)

    args, app = build_app_from_args([])
    assert args.log_format == "json"
    assert args.mlflow_experiment == "thesis-live"
    assert app.state.telemetry.config.log_format == "json"


def test_example06_compose_manifest_parses_cleanly() -> None:
    path = pathlib.Path(__file__).resolve().parents[1] / "examples/06_mlflow_observability/docker-compose.yml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert "mlflow" in doc["services"]
    assert "amortia-proxy" in doc["services"]
    assert doc["services"]["amortia-proxy"]["environment"]["AMORTIA_MLFLOW_TRACKING_URI"] == "http://mlflow:5000"
