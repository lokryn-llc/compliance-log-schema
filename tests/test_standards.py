"""Every OCSF, OpenTelemetry and Elastic ECS name this repo writes or maps to
must exist in the version of that standard it targets.

The reference snapshots in tests/reference/ come from the upstream schema
repositories; scripts/vendor_reference.py rebuilds them.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lokryn_compliance_log.mappings import (
    EVENT_TYPE_MAPPINGS,
    MCP_METHOD_NAMES,
    OUTCOME_TO_OCSF_STATUS,
    SENSITIVITY_TO_OCSF_CONFIDENTIALITY,
    SEVERITY_TO_OCSF_SEVERITY,
)
from lokryn_compliance_log.v1 import logentry_pb2

ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / "tests" / "reference"
OCSF = json.loads((REF / "ocsf.json").read_text(encoding="utf-8"))
OTEL = json.loads((REF / "otel.json").read_text(encoding="utf-8"))
ECS = json.loads((REF / "ecs.json").read_text(encoding="utf-8"))
OTEL_ATTRS = set(OTEL["attributes"])
ECS_FIELDS = set(ECS["fields"])

# Span-level fields in OTel (not attributes), so not in the attribute registry.
OTEL_SPAN_FIELDS = {"trace_id", "span_id", "parent_span_id", "duration_ms", "start_time", "end_time"}


def _standard(name: str, file: str) -> dict:
    return json.loads((ROOT / "mappings/standards" / name / file).read_text(encoding="utf-8"))


@pytest.mark.parametrize("value", sorted(EVENT_TYPE_MAPPINGS))
def test_ocsf_class_and_activity_exist(value):
    m = EVENT_TYPE_MAPPINGS[value]
    name = logentry_pb2.EventType.Name(value)
    cls = OCSF["classes"].get(str(m.ocsf_class_uid))
    assert cls, f"{name}: OCSF {OCSF['version']} has no class {m.ocsf_class_uid}"
    assert cls["name"] == m.ocsf_class_name, f"{name}: class {m.ocsf_class_uid} is {cls['name']}"
    assert not cls["deprecated"], f"{name}: {cls['name']} is deprecated in OCSF {OCSF['version']}"
    activity = cls["activities"].get(str(m.ocsf_activity_id))
    assert activity, f"{name}: {cls['name']} has no activity {m.ocsf_activity_id}"
    assert activity == m.ocsf_activity_name, (
        f"{name}: {cls['name']} activity {m.ocsf_activity_id} is {activity}, "
        f"not {m.ocsf_activity_name}"
    )


@pytest.mark.parametrize("value", sorted(EVENT_TYPE_MAPPINGS))
def test_otel_operation_name_exists(value):
    op = EVENT_TYPE_MAPPINGS[value].otel_operation_name
    if op is not None:
        assert op in OTEL["gen_ai.operation.name"], f"unknown gen_ai.operation.name {op!r}"


@pytest.mark.parametrize(
    "enum, table, ocsf_attr",
    [
        (logentry_pb2.Severity, SEVERITY_TO_OCSF_SEVERITY, "severity_id"),
        (logentry_pb2.Outcome, OUTCOME_TO_OCSF_STATUS, "status_id"),
        (logentry_pb2.Sensitivity, SENSITIVITY_TO_OCSF_CONFIDENTIALITY, "confidentiality_id"),
    ],
    ids=["severity", "outcome", "sensitivity"],
)
def test_enum_tables_cover_every_value_and_hit_real_ocsf_ids(enum, table, ocsf_attr):
    assert set(table) == {v.number for v in enum.DESCRIPTOR.values}
    allowed = {int(k) for k in OCSF["enums"][ocsf_attr]}
    for lokryn, ocsf_id in table.items():
        assert ocsf_id in allowed, f"{enum.Name(lokryn)} -> {ocsf_attr} {ocsf_id}"


def test_severity_is_monotonic():
    ordered = [SEVERITY_TO_OCSF_SEVERITY[v] for v in sorted(SEVERITY_TO_OCSF_SEVERITY)]
    assert ordered == sorted(ordered)


@pytest.mark.parametrize("value", sorted(MCP_METHOD_NAMES))
def test_mcp_method_names_exist(value):
    assert value in EVENT_TYPE_MAPPINGS
    assert MCP_METHOD_NAMES[value] in OTEL["mcp.method.name"]


def test_json_event_type_mappings_match_python():
    ocsf = {e["lokryn_value"]: e for e in _standard("ocsf", "event_type_mapping.json")["mappings"]}
    otel = {e["lokryn_value"]: e for e in _standard("otel-genai", "event_type_mapping.json")["mappings"]}
    assert set(ocsf) == set(EVENT_TYPE_MAPPINGS)
    for value, m in EVENT_TYPE_MAPPINGS.items():
        e = ocsf[value]
        assert (
            e["ocsf_class_uid"],
            e["ocsf_class_name"],
            e["ocsf_activity_id"],
            e["ocsf_activity_name"],
        ) == (m.ocsf_class_uid, m.ocsf_class_name, m.ocsf_activity_id, m.ocsf_activity_name), e[
            "lokryn_event_type"
        ]
        if value in otel:
            assert otel[value]["otel_operation_name"] == m.otel_operation_name, e["lokryn_event_type"]
        else:
            assert m.otel_operation_name is None, e["lokryn_event_type"]


def _ocsf_path_exists(path: str) -> bool:
    head, *rest = path.split(".")
    if head not in OCSF["attributes"]:
        return False
    obj = OCSF["attributes"][head]
    for part in rest:
        if obj is None or part not in OCSF["objects"].get(obj, {}):
            return False
        obj = OCSF["objects"][obj][part]
    return True


@pytest.mark.parametrize(
    "entry",
    _standard("ocsf", "field_mapping.json")["mappings"],
    ids=lambda e: e["lokryn_field"],
)
def test_ocsf_field_targets_exist(entry):
    assert _ocsf_path_exists(entry["target_field"]), entry["target_field"]


@pytest.mark.parametrize(
    "entry",
    _standard("otel-genai", "field_mapping.json")["mappings"],
    ids=lambda e: e["lokryn_field"],
)
def test_otel_field_targets_exist(entry):
    target = entry["target_field"]
    assert target in OTEL_SPAN_FIELDS or target in OTEL_ATTRS, target


@pytest.mark.parametrize(
    "entry",
    _standard("elastic-ecs", "field_mapping.json")["mappings"],
    ids=lambda e: e["lokryn_field"],
)
def test_ecs_field_targets_exist(entry):
    target = entry["target_field"]
    # labels.* is ECS's sanctioned place for custom keyword fields.
    assert target in ECS_FIELDS or target.startswith("labels."), target


def _flatten(d: dict, prefix: str = "") -> dict:
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict) and not k.endswith(("arguments", "result", "unmapped")):
            out.update(_flatten(v, key + "."))
        else:
            out[key] = v
    return out


@pytest.mark.parametrize(
    "path",
    sorted((ROOT / "mappings/standards/ocsf/examples").glob("*.json")),
    ids=lambda p: p.name,
)
def test_ocsf_examples_use_real_classes_and_fields(path):
    doc = json.loads(path.read_text(encoding="utf-8"))
    event = doc["ocsf"]
    cls = OCSF["classes"][str(event["class_uid"])]
    assert cls["activities"][str(event["activity_id"])] == event["activity_name"]
    assert event["class_name"] == cls["name"]
    assert event["category_uid"] == event["class_uid"] // 1000
    assert event["type_uid"] == event["class_uid"] * 100 + event["activity_id"]
    assert isinstance(event["time"], int), "OCSF time is epoch milliseconds"
    assert str(event["severity_id"]) in OCSF["enums"]["severity_id"]
    for key in _flatten(event):
        if key.startswith("unmapped"):
            continue
        assert _ocsf_path_exists(key), key
