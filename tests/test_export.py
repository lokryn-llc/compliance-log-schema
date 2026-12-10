"""The reference exporters only emit names that exist in the targeted
standards, fill OCSF's required fields, and agree with the mapping tables."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from google.protobuf import json_format
from hypothesis import given, settings

import lokryn_compliance_log as clog
from lokryn_compliance_log.v1 import logentry_pb2 as pb

from .test_roundtrip import log_requests
from .test_standards import OCSF, OTEL_ATTRS, _ocsf_path_exists

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = sorted((ROOT / "examples").rglob("*.json"))
OCSF_REQUIRED = {"category_uid", "class_uid", "activity_id", "type_uid", "severity_id", "status_id", "time", "metadata"}


def _paths(d: dict, prefix: str = ""):
    for k, v in d.items():
        key = prefix + k
        if key == "unmapped":
            continue
        if isinstance(v, dict):
            yield from _paths(v, key + ".")
        else:
            yield key


def _check_ocsf(event: dict) -> None:
    for path in _paths(event):
        assert _ocsf_path_exists(path), path
    cls = OCSF["classes"][str(event["class_uid"])]
    assert cls["name"] == event["class_name"]
    assert cls["activities"][str(event["activity_id"])] == event["activity_name"]
    assert event["type_uid"] == event["class_uid"] * 100 + event["activity_id"]
    assert event["category_uid"] == event["class_uid"] // 1000
    for attr in ("severity_id", "status_id", "confidentiality_id"):
        if attr in event:
            assert str(event[attr]) in OCSF["enums"][attr], (attr, event[attr])
    json.dumps(event)  # JSON-ready


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: str(p.relative_to(ROOT)))
def test_examples_export_to_valid_ocsf(path):
    record = json_format.ParseDict(json.loads(path.read_text(encoding="utf-8")), pb.LogRequest())
    event = clog.to_ocsf(record)
    _check_ocsf(event)
    assert OCSF_REQUIRED <= set(event)
    assert event["time"] == record.time.ToMilliseconds()


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: str(p.relative_to(ROOT)))
def test_examples_export_to_known_otel_attributes(path):
    record = json_format.ParseDict(json.loads(path.read_text(encoding="utf-8")), pb.LogRequest())
    attrs = clog.to_otel_attributes(record)
    assert set(attrs) <= OTEL_ATTRS, set(attrs) - OTEL_ATTRS
    if "mcp.method.name" in attrs:
        assert attrs["mcp.method.name"] in json.loads(
            (ROOT / "tests/reference/otel.json").read_text(encoding="utf-8")
        )["mcp.method.name"] or record.mcp.method


@settings(max_examples=200, deadline=None)
@given(log_requests())
def test_any_record_exports(record):
    # Unknown event types are allowed on the wire; they export as class 0
    # only if mapped, so restrict the structural check to known ones.
    event = clog.to_ocsf(record)
    if record.event_type in clog.EVENT_TYPE_MAPPINGS:
        _check_ocsf({**event, "time": event.get("time", 0)})
    assert set(clog.to_otel_attributes(record)) <= OTEL_ATTRS


def test_export_ignores_stale_stored_ocsf_fields():
    r = pb.LogRequest(event_type=clog.EVENT_FILE_ACCESS, ocsf_class_uid=4010, ocsf_activity_id=1)
    e = clog.to_ocsf(r)
    assert (e["class_uid"], e["activity_id"], e["type_uid"]) == (1001, 2, 100102)


def test_otel_export_of_a_model_call():
    r = clog.new_log_request(
        clog.EVENT_MODEL_INFERENCE,
        outcome=clog.OUTCOME_SUCCESS,
        actor_id="agent-1",
        genai=pb.GenAIPayload(
            provider="anthropic", model="m", input_tokens=10, finish_reason="end_turn",
            time_to_first_token_ms=180,
        ),
    )
    a = clog.to_otel_attributes(r)
    assert a["gen_ai.operation.name"] == "chat"
    assert a["gen_ai.provider.name"] == "anthropic"
    assert a["gen_ai.response.finish_reasons"] == ["end_turn"]
    assert a["gen_ai.response.time_to_first_chunk"] == 0.18


def test_otel_export_of_an_mcp_read_derives_the_method():
    r = pb.LogRequest(event_type=clog.EVENT_RESOURCE_READ, mcp=pb.MCPPayload(resource_uri="file:///x"))
    a = clog.to_otel_attributes(r)
    assert a["mcp.method.name"] == "resources/read"
    assert a["mcp.resource.uri"] == "file:///x"


def _load(rel):
    return json_format.ParseDict(
        json.loads((ROOT / "examples" / rel).read_text(encoding="utf-8")), pb.LogRequest()
    )


def test_ai_operation_profile_on_mcp_sampling():
    e = clog.to_ocsf(_load("mcp/sampling.json"))
    assert e["metadata"]["profiles"] == ["ai_operation"]
    assert e["ai_model"] == {"name": "claude-3-haiku-20240307", "ai_provider": "anthropic"}
    assert e["message_context"] == {"prompt_tokens": 150, "completion_tokens": 75, "total_tokens": 225}


def test_ai_operation_profile_on_mcp_tool_call():
    e = clog.to_ocsf(_load("mcp/tool_call.json"))
    cap = e["ai_capability"]
    assert (cap["name"], cap["type_id"], cap["source_id"]) == ("query", 1, 1)
    assert e["ai_agent"] == {"uid": "agent-assistant-001"}


def test_no_ai_profile_on_traditional_events():
    e = clog.to_ocsf(_load("traditional/login.json"))
    assert "profiles" not in e["metadata"] and "ai_model" not in e
