"""Structured JSON/text audit logging and OpenTelemetry -> MLflow 3 OTLP tracing for `amortia-proxy`.

Design goals:
- Zero overhead & zero crashes when observability is disabled or `opentelemetry` is not installed.
- Native MLflow 3.6+ OTLP ingestion (`<tracking_uri>/v1/traces` + `x-mlflow-experiment-id`) using
  lightweight OpenTelemetry packages (~5 MB) instead of bundling full MLflow into the proxy image.
- Full W3C `traceparent` propagation so `amortia.router` client spans stitch seamlessly with
  `amortia.proxy` spans in the MLflow GenAI Traces UI.
"""

from __future__ import annotations

import contextlib
import json
import logging
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Literal

import httpx

logger = logging.getLogger("amortia.proxy.audit")


class _NoOpSpan:
    """Drop-in span stub when OpenTelemetry is disabled or unavailable."""

    def set_attribute(self, key: str, value: Any) -> None:
        return None

    def set_attributes(self, attributes: Mapping[str, Any]) -> None:
        return None

    def record_exception(self, exc: BaseException) -> None:
        return None


@dataclass(frozen=True)
class TelemetryConfig:
    mlflow_tracking_uri: str | None = None
    mlflow_experiment: str = "amortia-proxy"
    otlp_endpoint: str | None = None
    log_format: Literal["text", "json"] = "text"
    service_name: str = "amortia-proxy"


def resolve_mlflow_experiment_id(
    tracking_uri: str,
    experiment_name: str,
    *,
    timeout_s: float = 3.0,
    retries: int = 3,
    transport: httpx.BaseTransport | None = None,
) -> str:
    """Resolve (or create) an MLflow experiment ID via MLflow's REST API, falling back to '0'."""
    base = tracking_uri.rstrip("/")
    for attempt in range(max(1, retries)):
        try:
            with httpx.Client(timeout=timeout_s, transport=transport) as client:
                r = client.get(
                    f"{base}/api/2.0/mlflow/experiments/get-by-name",
                    params={"experiment_name": experiment_name},
                )
                if r.status_code == 200:
                    exp = r.json().get("experiment") or {}
                    if "experiment_id" in exp:
                        return str(exp["experiment_id"])

                c = client.post(
                    f"{base}/api/2.0/mlflow/experiments/create",
                    json={"name": experiment_name},
                )
                if c.status_code == 200 and "experiment_id" in c.json():
                    return str(c.json()["experiment_id"])
        except Exception as exc:  # noqa: BLE001
            if attempt + 1 < retries:
                time.sleep(0.4)
            else:
                logger.warning(
                    "Could not resolve MLflow experiment '%s' at %s (%s); defaulting to experiment_id=0",
                    experiment_name,
                    base,
                    exc,
                )
    return "0"


class ProxyTelemetry:
    """Handles structured audit logging and optional OpenTelemetry -> MLflow 3 tracing."""

    def __init__(
        self,
        config: TelemetryConfig | None = None,
        *,
        tracer: Any | None = None,
        otlp_transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.config = config or TelemetryConfig()
        self.enabled = False
        self.experiment_id: str | None = None
        self.otlp_endpoint: str | None = None
        self._tracer: Any | None = tracer
        self._provider: Any | None = None

        self._configure_logger()

        if tracer is not None:
            self.enabled = True
            return

        if self.config.mlflow_tracking_uri or self.config.otlp_endpoint:
            self._init_otel(otlp_transport=otlp_transport)

    def _configure_logger(self) -> None:
        if not logger.handlers:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(message)s"))
            logger.addHandler(handler)
            logger.setLevel(logging.INFO)
            logger.propagate = False

    def _init_otel(self, *, otlp_transport: httpx.BaseTransport | None = None) -> None:
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
        except ImportError:
            logger.warning(
                "Observability requested but OpenTelemetry packages are not installed; "
                "install `pip install -e '.[observability]'` to enable MLflow OTLP tracing."
            )
            return

        headers: dict[str, str] = {}
        if self.config.otlp_endpoint:
            endpoint = self.config.otlp_endpoint
        else:
            assert self.config.mlflow_tracking_uri is not None
            endpoint = f"{self.config.mlflow_tracking_uri.rstrip('/')}/v1/traces"

        if self.config.mlflow_tracking_uri:
            self.experiment_id = resolve_mlflow_experiment_id(
                self.config.mlflow_tracking_uri,
                self.config.mlflow_experiment,
                transport=otlp_transport,
            )
            headers["x-mlflow-experiment-id"] = self.experiment_id

        resource = Resource.create(
            {
                "service.name": self.config.service_name,
                "mlflow.experimentName": self.config.mlflow_experiment,
            }
        )
        provider = TracerProvider(resource=resource)
        exporter = OTLPSpanExporter(endpoint=endpoint, headers=headers)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        self._provider = provider
        self._tracer = provider.get_tracer("amortia.proxy")
        self.otlp_endpoint = endpoint
        self.enabled = True

    def extract_context(self, headers: Mapping[str, str]) -> Any | None:
        if not self.enabled:
            return None
        try:
            from opentelemetry.propagate import extract

            return extract({k.lower(): v for k, v in headers.items()})
        except ImportError:
            return None

    @contextlib.contextmanager
    def start_span(
        self,
        name: str,
        *,
        attributes: Mapping[str, Any] | None = None,
        context: Any | None = None,
    ) -> Iterator[Any]:
        if not self.enabled or self._tracer is None:
            yield _NoOpSpan()
            return

        kwargs: dict[str, Any] = {}
        if context is not None:
            kwargs["context"] = context

        with self._tracer.start_as_current_span(name, **kwargs) as span:
            if attributes:
                for key, value in attributes.items():
                    if value is not None:
                        span.set_attribute(key, value)
            yield span

    def log_event(self, event: str, **fields: Any) -> str:
        """Emit a structured JSON or concise key=value audit log entry and return the formatted line."""
        record = {
            "ts": round(time.time(), 3),
            "event": event,
            **{k: v for k, v in fields.items() if v is not None},
        }
        if self.config.log_format == "json":
            line = json.dumps(record, sort_keys=True, separators=(",", ":"))
        else:
            kv = " ".join(f"{k}={v}" for k, v in record.items() if k != "ts")
            line = f"[amortia-proxy] {kv}"
        logger.info(line)
        return line

    def shutdown(self) -> None:
        if self._provider is not None:
            self._provider.force_flush()
            self._provider.shutdown()
