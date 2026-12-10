"""Write-time helpers: fill the derived fields and check a record.

The schema stores OCSF and OTel classifications next to the canonical
``event_type`` so exports need no lookup. Those copies are only useful if
every writer fills them the same way, so writers should build records with
:func:`new_log_request` or pass them through :func:`stamp` before emitting.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from importlib import metadata as _metadata
from typing import Any, Optional

from lokryn_compliance_log.mappings import EVENT_TYPE_MAPPINGS, get_mapping, get_mcp_method_name
from lokryn_compliance_log.v1 import logentry_pb2

try:
    SCHEMA_VERSION = _metadata.version("lokryn-compliance-log")
except _metadata.PackageNotFoundError:  # running from a source checkout
    SCHEMA_VERSION = "0+unknown"
"""Version of this package, written to ``metadata.schema_version``.

It names the mapping tables used for the derived ``ocsf_*`` / ``otel_*``
fields, so an exporter can tell which table a stored record was stamped with.
"""

def uuid7(now: Optional[datetime] = None) -> str:
    """A UUIDv7 (RFC 9562) string: 48-bit Unix milliseconds, then randomness,
    so ids sort by creation time."""
    ms = int((now or datetime.now(timezone.utc)).timestamp() * 1000) & ((1 << 48) - 1)
    rand = int.from_bytes(os.urandom(10), "big")
    value = (ms << 80) | (0x7 << 76) | ((rand >> 62) & 0xFFF) << 64 | (0b10 << 62) | (
        rand & ((1 << 62) - 1)
    )
    return str(uuid.UUID(int=value))


def stamp(
    record: logentry_pb2.LogRequest, *, now: Optional[datetime] = None
) -> logentry_pb2.LogRequest:
    """Fill the fields derived from ``event_type`` and the write time.

    - ``ocsf_class_uid``, ``ocsf_activity_id`` and ``otel_operation_name`` are
      always (re)set from ``event_type``; they are derived, never input.
    - ``time`` is set to ``now`` (default: the current UTC time) if unset.
    - ``metadata.schema_version`` is set to :data:`SCHEMA_VERSION` if empty.
    - ``event_id`` is set to a new :func:`uuid7` if empty.
    - ``mcp.method`` is set from ``event_type`` if the record carries an MCP
      payload, the method is empty, and the event type names one method.

    Modifies ``record`` in place and returns it.
    """
    m = get_mapping(record.event_type)
    record.ocsf_class_uid = m.ocsf_class_uid
    record.ocsf_activity_id = m.ocsf_activity_id
    record.otel_operation_name = m.otel_operation_name or ""
    if not record.HasField("time"):
        record.time.FromDatetime(now or datetime.now(timezone.utc))
    if not record.metadata.schema_version:
        record.metadata.schema_version = SCHEMA_VERSION
    if not record.event_id:
        record.event_id = uuid7(record.time.ToDatetime(tzinfo=timezone.utc))
    if record.HasField("mcp") and not record.mcp.method:
        record.mcp.method = get_mcp_method_name(record.event_type) or ""
    return record


def new_log_request(
    event_type: int, *, now: Optional[datetime] = None, **fields: Any
) -> logentry_pb2.LogRequest:
    """Build a stamped :class:`LogRequest`.

    >>> from lokryn_compliance_log import EVENT_TOOL_INVOCATION, OUTCOME_SUCCESS
    >>> r = new_log_request(EVENT_TOOL_INVOCATION, outcome=OUTCOME_SUCCESS, actor_id="agent-1")
    >>> (r.ocsf_class_uid, r.ocsf_activity_id, r.otel_operation_name)
    (6003, 1, 'execute_tool')
    """
    return stamp(logentry_pb2.LogRequest(event_type=event_type, **fields), now=now)


def problems(record: logentry_pb2.LogRequest) -> list[str]:
    """Return what is wrong with a record that is about to be written.

    An empty list means the record is complete enough to be audit evidence:
    a known event type, an outcome, a timestamp, an actor, and derived fields
    that agree with ``event_type``.
    """
    out = []
    if record.event_type not in EVENT_TYPE_MAPPINGS:
        out.append(f"event_type {record.event_type} is unspecified or unknown")
    if record.outcome == logentry_pb2.OUTCOME_UNKNOWN:
        out.append("outcome is unset")
    if not record.HasField("time"):
        out.append("time is unset")
    if not record.actor_id:
        out.append("actor_id is empty")
    if not record.event_id:
        out.append("event_id is empty")
    m = get_mapping(record.event_type)
    derived = (record.ocsf_class_uid, record.ocsf_activity_id, record.otel_operation_name)
    expected = (m.ocsf_class_uid, m.ocsf_activity_id, m.otel_operation_name or "")
    if derived != expected:
        out.append(
            f"derived fields {derived} disagree with event_type (expected {expected}); call stamp()"
        )
    return out
