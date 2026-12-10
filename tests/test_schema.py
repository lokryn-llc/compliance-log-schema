"""Consistency checks between the .proto, the generated Python, the
pre-computed mappings, and the JSON examples and mapping files."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from google.protobuf import descriptor_pb2, json_format

import lokryn_compliance_log as clog
from lokryn_compliance_log.mappings import EVENT_TYPE_MAPPINGS, get_mapping
from lokryn_compliance_log.v1 import logentry_pb2

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = sorted((ROOT / "examples").rglob("*.json"))
EVENT_TYPES = {
    v.number: v.name for v in logentry_pb2.EventType.DESCRIPTOR.values if v.number != 0
}


def test_generated_code_matches_proto(tmp_path):
    """logentry_pb2.py must be regenerated whenever proto/logentry.proto changes."""
    grpc_tools = pytest.importorskip("grpc_tools")
    from grpc_tools import protoc

    include = Path(grpc_tools.__file__).parent / "_proto"
    out = tmp_path / "set.pb"
    rc = protoc.main(
        [
            "protoc",
            f"-I{ROOT}",
            f"-I{include}",
            f"--descriptor_set_out={out}",
            "proto/logentry.proto",
        ]
    )
    assert rc == 0
    compiled = descriptor_pb2.FileDescriptorSet.FromString(out.read_bytes()).file[0]

    generated = descriptor_pb2.FileDescriptorProto()
    logentry_pb2.DESCRIPTOR.CopyToProto(generated)
    # buf's remote plugin also records json_name; protoc's descriptor set does
    # too, so the two should be identical field for field.
    assert generated == compiled


def test_every_event_type_has_a_mapping():
    assert set(EVENT_TYPES) == set(EVENT_TYPE_MAPPINGS)


def test_unknown_event_type_falls_back():
    assert get_mapping(9999).ocsf_class_uid == 0


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: str(p.relative_to(ROOT)))
def test_examples_are_valid_log_requests(path):
    """Examples parse strictly (no unknown fields) and use the right OCSF values."""
    data = json.loads(path.read_text(encoding="utf-8"))
    msg = json_format.ParseDict(data, clog.LogRequest())
    mapping = get_mapping(msg.event_type)
    assert msg.event_type in EVENT_TYPES
    if msg.ocsf_class_uid:
        assert (msg.ocsf_class_uid, msg.ocsf_activity_id) == (
            mapping.ocsf_class_uid,
            mapping.ocsf_activity_id,
        ), f"{path.name} disagrees with mappings.py"
    assert msg.otel_operation_name == (mapping.otel_operation_name or ""), (
        f"{path.name} disagrees with mappings.py"
    )


def test_ocsf_event_type_json_matches_python_mappings():
    doc = json.loads(
        (ROOT / "mappings/standards/ocsf/event_type_mapping.json").read_text(encoding="utf-8")
    )
    for entry in doc["mappings"]:
        value = entry["lokryn_value"]
        assert EVENT_TYPES[value] == entry["lokryn_event_type"]
        m = EVENT_TYPE_MAPPINGS[value]
        assert (m.ocsf_class_uid, m.ocsf_activity_id) == (
            entry["ocsf_class_uid"],
            entry["ocsf_activity_id"],
        ), entry["lokryn_event_type"]


@pytest.mark.parametrize(
    "path",
    sorted((ROOT / "mappings/standards").glob("*/event_type_mapping.json")),
    ids=lambda p: p.parent.name,
)
def test_event_type_mapping_files_use_real_event_types(path):
    doc = json.loads(path.read_text(encoding="utf-8"))
    for entry in doc["mappings"]:
        if "lokryn_value" in entry:
            assert EVENT_TYPES.get(entry["lokryn_value"]) == entry["lokryn_event_type"]
        else:
            assert entry["lokryn_event_type"] in EVENT_TYPES.values()


def test_all_json_files_parse():
    for path in ROOT.glob("mappings/**/*.json"):
        json.loads(path.read_text(encoding="utf-8"))


def _readme_blocks():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    parts = text.split("```python\n")[1:]
    return [p.split("```", 1)[0] for p in parts]


@pytest.mark.parametrize("index", range(len(_readme_blocks())))
def test_readme_python_examples_run(index):
    """Every Python snippet in the README must run against the package."""
    exec(compile(_readme_blocks()[index], f"README.md[python block {index}]", "exec"), {})
