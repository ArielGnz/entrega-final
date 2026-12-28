"""Trazabilidad con OpenTelemetry + OpenInference.

* Exporta a Arize Phoenix (OTLP/HTTP) si PHOENIX_COLLECTOR_ENDPOINT está definido.
* SIEMPRE escribe además cada span en traces/spans-*.jsonl, así hay evidencia local
  aunque Phoenix no esté levantado (la usa scripts/run_evidence.py).
* Instrumenta LangChain/LangGraph (nodos, LLM, tools) y el SDK de OpenAI (embeddings)."""
import json
import logging
import time
from pathlib import Path
from typing import Sequence

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter, SpanExportResult

from intelligence.config import Settings

log = logging.getLogger(__name__)
_provider: TracerProvider | None = None


class JsonlSpanExporter(SpanExporter):
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        with self._path.open("a", encoding="utf-8") as f:
            for s in spans:
                ctx, parent = s.get_span_context(), s.parent
                f.write(json.dumps({
                    "trace_id": f"{ctx.trace_id:032x}",
                    "span_id": f"{ctx.span_id:016x}",
                    "parent_id": f"{parent.span_id:016x}" if parent else None,
                    "name": s.name,
                    "start_ns": s.start_time, "end_ns": s.end_time,
                    "status": s.status.status_code.name,
                    "attributes": {k: _clip(v) for k, v in (s.attributes or {}).items()},
                }, ensure_ascii=False, default=str) + "\n")
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        pass


def _clip(v, n: int = 4000):
    return v[:n] if isinstance(v, str) else v


def setup_tracing(settings: Settings) -> TracerProvider:
    global _provider
    if _provider is not None:
        return _provider

    resource = Resource.create({
        "service.name": settings.phoenix_project_name,
        "openinference.project.name": settings.phoenix_project_name,  # proyecto en Phoenix
    })
    provider = TracerProvider(resource=resource)

    stamp = time.strftime("%Y%m%d")
    provider.add_span_processor(SimpleSpanProcessor(
        JsonlSpanExporter(settings.local_trace_dir / f"spans-{stamp}.jsonl")))

    if settings.phoenix_collector_endpoint:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        endpoint = settings.phoenix_collector_endpoint.rstrip("/") + "/v1/traces"
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        log.info("Trazas -> Phoenix (%s)", endpoint)

    trace.set_tracer_provider(provider)

    from openinference.instrumentation.langchain import LangChainInstrumentor
    from openinference.instrumentation.openai import OpenAIInstrumentor

    LangChainInstrumentor().instrument(tracer_provider=provider)
    OpenAIInstrumentor().instrument(tracer_provider=provider)
    _provider = provider
    return provider


def get_tracer() -> trace.Tracer:
    return trace.get_tracer("intelligence")


def shutdown_tracing() -> None:
    if _provider is not None:
        _provider.force_flush()
        _provider.shutdown()
