"""Serialization round trips and wire stability.

- Any LogRequest survives binary and both JSON spellings unchanged.
- Bytes written by the Python runtime decode identically in protoc (C++),
  so a reader in another language sees the same record.
- tests/golden/*.binpb pins the wire bytes of every example: if a field
  number or type ever changes, these fail even if buf breaking were skipped.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from google.protobuf import json_format, text_format
from google.protobuf.struct_pb2 import Struct
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import lokryn_compliance_log as clog
from lokryn_compliance_log.v1 import logentry_pb2 as pb

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "golden"
EXAMPLES = sorted((ROOT / "examples").rglob("*.json"))

text = st.text(max_size=40)
i32 = st.integers(min_value=-(2**31), max_value=2**31 - 1)
i64 = st.integers(min_value=-(2**63), max_value=2**63 - 1)
finite = st.floats(allow_nan=False, allow_infinity=False, width=64)


def _enum(enum):
    return st.sampled_from([v.number for v in enum.DESCRIPTOR.values])


# Struct values are JSON: numbers are doubles, so stay within the range a
# double holds exactly to keep equality meaningful.
json_leaf = st.none() | st.booleans() | st.integers(-(2**53), 2**53) | text
json_value = st.recursive(
    json_leaf,
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(text, inner, max_size=3),
    max_leaves=8,
)
structs = st.dictionaries(text, json_value, max_size=4).map(
    lambda d: json_format.ParseDict(d, Struct())
)


@st.composite
def messages(draw):
    return pb.Message(role=draw(text), content=draw(text), name=draw(text))


@st.composite
def tool_calls(draw):
    return pb.ToolCall(id=draw(text), name=draw(text), arguments=draw(text), result=draw(text))


@st.composite
def genai(draw):
    return pb.GenAIPayload(
        model=draw(text),
        provider=draw(text),
        input_tokens=draw(i32),
        output_tokens=draw(i32),
        total_tokens=draw(i32),
        temperature=draw(finite),
        max_tokens=draw(i32),
        top_p=draw(finite),
        finish_reason=draw(text),
        time_to_first_token_ms=draw(i64),
        response_id=draw(text),
        input_messages=draw(st.lists(messages(), max_size=2)),
        output_messages=draw(st.lists(messages(), max_size=2)),
        tool_calls=draw(st.lists(tool_calls(), max_size=2)),
    )


@st.composite
def mcp(draw):
    p = pb.MCPPayload(
        protocol_version=draw(text),
        request_id=draw(text),
        tool_name=draw(text),
        resource_uri=draw(text),
        resource_mime_type=draw(text),
        client_capabilities=draw(st.lists(text, max_size=3)),
        server_capabilities=draw(st.lists(text, max_size=3)),
        method=draw(text),
        prompt_name=draw(text),
    )
    if draw(st.booleans()):
        p.tool_arguments.CopyFrom(draw(structs))
    if draw(st.booleans()):
        p.tool_result.CopyFrom(draw(structs))
    if draw(st.booleans()):
        p.prompt_arguments.CopyFrom(draw(structs))
    if draw(st.booleans()):
        p.sampling.CopyFrom(draw(genai()))
    return p


timestamps = st.datetimes(
    min_value=datetime(1970, 1, 1), max_value=datetime(9999, 12, 31), timezones=st.just(timezone.utc)
)


@st.composite
def log_requests(draw):
    r = pb.LogRequest(
        event_type=draw(_enum(pb.EventType)),
        outcome=draw(_enum(pb.Outcome)),
        severity=draw(_enum(pb.Severity)),
        sensitivity=draw(_enum(pb.Sensitivity)),
        ocsf_class_uid=draw(i32),
        ocsf_activity_id=draw(i32),
        otel_operation_name=draw(text),
        duration_ms=draw(i64),
        actor_id=draw(text),
        actor_type=draw(text),
        component=draw(text),
        environment=draw(text),
        resource=draw(text),
        message=draw(text),
        trace_id=draw(text),
        span_id=draw(text),
        parent_span_id=draw(text),
        session_id=draw(text),
        policy_tags=draw(st.lists(text, max_size=3)),
        client_id=draw(text),
        client_version=draw(text),
        server_id=draw(text),
        server_version=draw(text),
        request_size_bytes=draw(i64),
        response_size_bytes=draw(i64),
        geo_region=draw(text),
        event_id=draw(text),
    )
    if draw(st.booleans()):
        r.time.FromDatetime(draw(timestamps))
    if draw(st.booleans()):
        r.metadata.CopyFrom(
            pb.Metadata(
                schema_version=draw(text),
                product_name=draw(text),
                product_version=draw(text),
                vendor_name=draw(text),
            )
        )
    kind = draw(st.sampled_from(["none", "genai", "mcp", "data"]))
    if kind == "genai":
        r.genai.CopyFrom(draw(genai()))
    elif kind == "mcp":
        r.mcp.CopyFrom(draw(mcp()))
    elif kind == "data":
        r.data.CopyFrom(draw(structs))
    return r


SETTINGS = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@SETTINGS
@given(log_requests())
def test_binary_round_trip(msg):
    data = msg.SerializeToString()
    back = pb.LogRequest.FromString(data)
    assert back == msg
    assert back.SerializeToString(deterministic=True) == msg.SerializeToString(deterministic=True)


@SETTINGS
@given(log_requests(), st.booleans())
def test_json_round_trip(msg, proto_names):
    # Both the proto field names (what mcp-log writes) and the lowerCamelCase
    # JSON names must parse back to the same message.
    as_json = json_format.MessageToJson(msg, preserving_proto_field_name=proto_names)
    back = json_format.Parse(as_json, pb.LogRequest())
    assert back == msg


@SETTINGS
@given(log_requests())
def test_text_format_round_trip(msg):
    assert text_format.Parse(text_format.MessageToString(msg), pb.LogRequest()) == msg


def _protoc(*args: str, stdin: bytes) -> bytes:
    pytest.importorskip("grpc_tools")
    import grpc_tools

    include = Path(grpc_tools.__file__).parent / "_proto"
    proc = subprocess.run(
        [sys.executable, "-m", "grpc_tools.protoc", f"-I{ROOT}", f"-I{include}", *args],
        input=stdin,
        capture_output=True,
        check=True,
        cwd=ROOT,
    )
    return proc.stdout


@settings(max_examples=25, deadline=None)
@given(log_requests())
def test_protoc_decodes_python_bytes(msg):
    """The C++ implementation reads Python-written bytes as the same record,
    and re-encodes them to bytes Python reads back unchanged."""
    decoded = _protoc(
        "--decode=lokryn.compliance.v1.LogRequest",
        "proto/logentry.proto",
        stdin=msg.SerializeToString(),
    )
    assert text_format.Parse(decoded.decode("utf-8"), pb.LogRequest()) == msg
    encoded = _protoc(
        "--encode=lokryn.compliance.v1.LogRequest", "proto/logentry.proto", stdin=decoded
    )
    assert pb.LogRequest.FromString(encoded) == msg


def _example(path: Path) -> pb.LogRequest:
    return json_format.ParseDict(json.loads(path.read_text(encoding="utf-8")), pb.LogRequest())


def _golden_path(path: Path) -> Path:
    rel = path.relative_to(ROOT / "examples").with_suffix(".binpb")
    return GOLDEN / rel


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: str(p.relative_to(ROOT)))
def test_examples_match_golden_bytes(path):
    golden = _golden_path(path)
    assert golden.exists(), f"missing {golden}; run: python {Path(__file__).name} --regen"
    assert pb.LogRequest.FromString(golden.read_bytes()) == _example(path)
    assert _example(path).SerializeToString(deterministic=True) == golden.read_bytes()


def test_stamp_fills_derived_fields_and_problems_accepts_result():
    r = clog.new_log_request(
        clog.EVENT_TOOL_LIST,
        outcome=clog.OUTCOME_SUCCESS,
        actor_id="agent-1",
        now=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    assert (r.ocsf_class_uid, r.ocsf_activity_id, r.otel_operation_name) == (6003, 2, "")
    assert r.time.ToDatetime(tzinfo=timezone.utc) == datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert r.metadata.schema_version == clog.SCHEMA_VERSION
    assert clog.problems(r) == []


def test_stamp_overwrites_stale_derived_fields_but_keeps_time():
    r = pb.LogRequest(event_type=clog.EVENT_FILE_ACCESS, ocsf_class_uid=4010, ocsf_activity_id=1)
    r.time.FromDatetime(datetime(2025, 6, 1, tzinfo=timezone.utc))
    r.metadata.schema_version = "custom"
    clog.stamp(r)
    assert (r.ocsf_class_uid, r.ocsf_activity_id) == (1001, 2)
    assert r.time.ToDatetime(tzinfo=timezone.utc).year == 2025
    assert r.metadata.schema_version == "custom"


def test_stamp_sets_event_id_and_mcp_method():
    when = datetime(2026, 3, 1, tzinfo=timezone.utc)
    r = clog.new_log_request(
        clog.EVENT_RESOURCE_READ, now=when, mcp=pb.MCPPayload(resource_uri="file:///a")
    )
    assert r.mcp.method == "resources/read"
    import uuid

    u = uuid.UUID(r.event_id)
    assert u.version == 7 and u.variant == uuid.RFC_4122
    assert int.from_bytes(u.bytes[:6], "big") == int(when.timestamp() * 1000)
    # An id or method the writer chose is kept.
    r2 = clog.new_log_request(
        clog.EVENT_TOOL_INVOCATION, event_id="fixed", mcp=pb.MCPPayload(method="custom/x")
    )
    assert (r2.event_id, r2.mcp.method) == ("fixed", "custom/x")


def test_uuid7_sorts_by_time():
    a = clog.uuid7(datetime(2026, 1, 1, tzinfo=timezone.utc))
    b = clog.uuid7(datetime(2026, 1, 2, tzinfo=timezone.utc))
    assert a < b


def test_problems_flags_incomplete_and_stale_records():
    assert len(clog.problems(pb.LogRequest())) == 5
    r = clog.new_log_request(clog.EVENT_LOGIN, outcome=clog.OUTCOME_SUCCESS, actor_id="u")
    r.ocsf_activity_id = 9
    assert any("stamp()" in p for p in clog.problems(r))


def _regen() -> None:
    for path in EXAMPLES:
        out = _golden_path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(_example(path).SerializeToString(deterministic=True))
        print("wrote", out.relative_to(ROOT))


if __name__ == "__main__":
    if "--regen" in sys.argv:
        _regen()
