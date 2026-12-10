"""Reference exporters: a LogRequest as an OCSF 1.10.0 event or as OTel
span attributes.

These turn the mapping tables in ``mappings/standards`` into code, so the
tables are exercised by tests instead of only documented. Empty fields are
left out of the output.
"""

from __future__ import annotations

from typing import Any

from google.protobuf.json_format import MessageToDict

from lokryn_compliance_log.mappings import (
    get_mapping,
    get_mcp_method_name,
    get_ocsf_confidentiality_id,
    get_ocsf_severity_id,
    get_ocsf_status_id,
)
from lokryn_compliance_log.v1 import logentry_pb2

OCSF_VERSION = "1.10.0"


def _prune(value: Any) -> Any:
    """Drop empty strings, zeros that mean unset, empty lists and dicts."""
    if isinstance(value, dict):
        out = {k: _prune(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v not in ("", None, [], {})}
    if isinstance(value, list):
        return [v for v in (_prune(v) for v in value) if v not in ("", None, [], {})]
    return value


_AI_EVENTS = set(range(20, 27)) | set(range(30, 43))

# MCP primitive kind per event, for ai_capability.type_id (1 Tool, 2 Resource,
# 3 Prompt Template).
_CAPABILITY_KIND = {
    logentry_pb2.EVENT_TOOL_INVOCATION: 1,
    logentry_pb2.EVENT_TOOL_LIST: 1,
    logentry_pb2.EVENT_RESOURCE_READ: 2,
    logentry_pb2.EVENT_RESOURCE_LIST: 2,
    logentry_pb2.EVENT_PROMPT_LIST: 3,
}


def _ai_operation(record: logentry_pb2.LogRequest) -> dict[str, Any]:
    """OCSF 1.10 AI Operation profile attributes for AI and MCP events."""
    out: dict[str, Any] = {}
    genai = None
    if record.HasField("genai"):
        genai = record.genai
    elif record.HasField("mcp") and record.mcp.HasField("sampling"):
        genai = record.mcp.sampling
    if genai is not None:
        if genai.model and genai.provider:  # both required by ai_model
            out["ai_model"] = {"name": genai.model, "ai_provider": genai.provider}
        out["message_context"] = {
            "prompt_tokens": genai.input_tokens or None,
            "completion_tokens": genai.output_tokens or None,
            "total_tokens": genai.total_tokens or None,
        }
    if record.HasField("mcp"):
        p = record.mcp
        kind = 3 if p.prompt_name else _CAPABILITY_KIND.get(record.event_type)
        name = p.prompt_name or p.tool_name or p.resource_uri
        if name:  # ai_capability.name is required
            out["ai_capability"] = {
                "name": name,
                "type_id": kind or 0,
                "source_id": 1,  # MCP
                "uri": p.resource_uri,
                "service": {"name": record.server_id, "version": record.server_version},
            }
    if record.actor_type == "agent" and record.actor_id:
        out["ai_agent"] = {"uid": record.actor_id}
    return out


def to_ocsf(record: logentry_pb2.LogRequest) -> dict[str, Any]:
    """Export a record as an OCSF 1.10.0 event (a JSON-ready dict).

    The class and activity come from ``event_type``, not from the stored
    ``ocsf_*`` fields, so records stamped with an older mapping table export
    correctly.
    """
    m = get_mapping(record.event_type)
    labels = [f"environment:{record.environment}"] if record.environment else []
    labels += [f"policy:{t}" for t in record.policy_tags]
    payload = record.WhichOneof("payload")
    unmapped: dict[str, Any] = {
        "lokryn_event_type": logentry_pb2.EventType.Name(record.event_type)
        if record.event_type in logentry_pb2.EventType.values()
        else record.event_type,
        "client_id": record.client_id,
        "client_version": record.client_version,
        "server_id": record.server_id,
        "server_version": record.server_version,
        "span_id": record.span_id,
        "parent_span_id": record.parent_span_id,
        "geo_region": record.geo_region,
    }
    if payload:
        unmapped[payload] = MessageToDict(
            getattr(record, payload), preserving_proto_field_name=True
        )
    event = {
        "category_uid": m.ocsf_class_uid // 1000,
        "class_uid": m.ocsf_class_uid,
        "class_name": m.ocsf_class_name,
        "activity_id": m.ocsf_activity_id,
        "activity_name": m.ocsf_activity_name,
        "type_uid": m.ocsf_class_uid * 100 + m.ocsf_activity_id,
        "severity_id": get_ocsf_severity_id(record.severity),
        "status_id": get_ocsf_status_id(record.outcome),
        "confidentiality_id": get_ocsf_confidentiality_id(record.sensitivity),
        "time": record.time.ToMilliseconds() if record.HasField("time") else None,
        "duration": record.duration_ms or None,
        "message": record.message,
        "actor": {"user": {"uid": record.actor_id, "type": record.actor_type}},
        "dst_endpoint": {"name": record.resource},
        "session": {"uid": record.session_id},
        "metadata": {
            "version": OCSF_VERSION,
            "uid": record.event_id,
            "correlation_uid": record.trace_id,
            "labels": labels,
            "product": {
                "name": record.metadata.product_name,
                "version": record.metadata.product_version,
                "vendor_name": record.metadata.vendor_name,
                "feature": {"name": record.component},
            },
        },
        "unmapped": unmapped,
    }
    if record.event_type in _AI_EVENTS:
        event["metadata"]["profiles"] = ["ai_operation"]
        event.update(_ai_operation(record))
    out = _prune(event)
    # Required by OCSF even when unknown.
    for key in ("severity_id", "status_id"):
        out.setdefault(key, 0)
    out.setdefault("metadata", {}).setdefault("version", OCSF_VERSION)
    return out


def to_otel_attributes(record: logentry_pb2.LogRequest) -> dict[str, Any]:
    """Export a record as OpenTelemetry span attributes (GenAI and MCP
    semantic conventions). Span fields (trace id, span id, timing) are not
    attributes and are left to the caller."""
    m = get_mapping(record.event_type)
    attrs: dict[str, Any] = {
        "gen_ai.operation.name": m.otel_operation_name,
        "service.name": record.component,
        "deployment.environment.name": record.environment,
        "user.id": record.actor_id,
        "session.id": record.session_id,
    }
    genai = None
    if record.HasField("genai"):
        genai = record.genai
    elif record.HasField("mcp"):
        p = record.mcp
        attrs.update(
            {
                "mcp.method.name": p.method or get_mcp_method_name(record.event_type),
                "mcp.protocol.version": p.protocol_version,
                "mcp.resource.uri": p.resource_uri,
                "mcp.session.id": record.session_id,
                "gen_ai.tool.name": p.tool_name,
                "gen_ai.prompt.name": p.prompt_name,
            }
        )
        if p.HasField("sampling"):
            genai = p.sampling
    if genai is not None:
        attrs.update(
            {
                "gen_ai.provider.name": genai.provider,
                "gen_ai.request.model": genai.model,
                "gen_ai.request.max_tokens": genai.max_tokens or None,
                "gen_ai.request.temperature": genai.temperature or None,
                "gen_ai.request.top_p": genai.top_p or None,
                "gen_ai.response.id": genai.response_id,
                "gen_ai.response.finish_reasons": [genai.finish_reason]
                if genai.finish_reason
                else None,
                "gen_ai.response.time_to_first_chunk": genai.time_to_first_token_ms / 1000
                if genai.time_to_first_token_ms
                else None,
                "gen_ai.usage.input_tokens": genai.input_tokens or None,
                "gen_ai.usage.output_tokens": genai.output_tokens or None,
            }
        )
    return _prune(attrs)
