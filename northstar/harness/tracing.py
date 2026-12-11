"""Tracing with the OpenTelemetry SDK, using the GenAI span names
(invoke_agent / chat / execute_tool) so the traces would read the same in
Langfuse, LangSmith or anything else that speaks OTel.

Nothing is exported over the network. Spans are kept in memory and written to
traces/<ticket>.json, which is what the demo app and QA read.
"""
import json
from contextlib import contextmanager

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult

from northstar.config import TRACES


class _Keep(SpanExporter):
    def __init__(self):
        self.spans = []

    def export(self, spans):
        self.spans.extend(spans)
        return SpanExportResult.SUCCESS

    def shutdown(self):
        pass


_keep = _Keep()
_provider = TracerProvider()
_provider.add_span_processor(SimpleSpanProcessor(_keep))
otel = _provider.get_tracer("northstar.ops_desk")


def _flat(v):
    if isinstance(v, (str, bool, int, float)):
        return v
    return json.dumps(v, default=str)


@contextmanager
def span(name, **attrs):
    with otel.start_as_current_span(name) as sp:
        for k, v in attrs.items():
            if v is not None:
                sp.set_attribute(k, _flat(v))
        yield sp


def put(sp, **attrs):
    for k, v in attrs.items():
        if v is not None:
            sp.set_attribute(k.replace("__", "."), _flat(v))


def take(trace_id):
    """Pull the finished spans for one trace out of memory, oldest first."""
    mine = [s for s in _keep.spans if s.context.trace_id == trace_id]
    _keep.spans[:] = [s for s in _keep.spans if s.context.trace_id != trace_id]
    mine.sort(key=lambda s: s.start_time)
    t0 = mine[0].start_time if mine else 0
    out = []
    for s in mine:
        attrs = {}
        for k, v in s.attributes.items():
            if isinstance(v, str) and v[:1] in "[{":
                try:
                    v = json.loads(v)
                except ValueError:
                    pass
            attrs[k] = v
        out.append({
            "span_id": format(s.context.span_id, "016x"),
            "parent_id": format(s.parent.span_id, "016x") if s.parent else None,
            "name": s.name,
            "start_ms": round((s.start_time - t0) / 1e6, 1),
            "duration_ms": round((s.end_time - s.start_time) / 1e6, 1),
            "attributes": attrs,
        })
    return out


def save(ticket_id, record):
    TRACES.mkdir(exist_ok=True)
    path = TRACES / f"{ticket_id}.json"
    path.write_text(json.dumps(record, indent=2, default=str) + "\n")
    return path
