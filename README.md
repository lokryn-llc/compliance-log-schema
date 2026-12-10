# lokryn-compliance-log-schema

Protocol Buffers schema for compliance-grade audit logging. Built for SOC2, HIPAA, and PCI environments. Works everywhere, optimized for AI/agent systems.

## The Problem

There's no standard for compliance-grade audit logging. Everyone rolls their own. When you need to prove what happened, when, and why—especially with AI agents making autonomous decisions—you're stuck stitching together ad-hoc logs that weren't designed for auditors.

## The Solution

A single, opinionated schema that covers:

- Traditional audit events (login, file access, config changes)
- AI/agent-specific events (tool calls, model inference, autonomous decisions)
- Sensitivity classification for data handling policies
- Outcome tracking for success/failure analysis

One format. Drop-in ready for any logging system. Built for compliance teams to actually use.

---

## Installation

### Python (PyPI)

```bash
pip install lokryn-compliance-log
```

Requires Python 3.10+ and `protobuf>=6.33.2`.

### Other languages (Buf)

The schema is published on the Buf Schema Registry as
[`buf.build/lokryn/compliance-log-schema`](https://buf.build/lokryn/compliance-log-schema).
Add it to your `buf.yaml`:

```yaml
deps:
  - buf.build/lokryn/compliance-log-schema
```

Then run:

```bash
buf dep update
buf generate
```

The schema is a single file, [`proto/logentry.proto`](proto/logentry.proto),
package `lokryn.compliance.v1`, so plain `protoc` works too.

---

## Schema overview

One message, `LogRequest`, describes one auditable event. The canonical
classification is `event_type`, `outcome`, `severity` and `sensitivity`; the
`ocsf_*` and `otel_operation_name` fields are copies derived from
`event_type` so exports need no lookup (fill them with `stamp()`, below).

| Group | Fields |
|---|---|
| Record identity | `event_id` (UUIDv7, filled by `stamp()`) |
| Classification | `event_type`, `outcome`, `severity`, `sensitivity` |
| Derived (write time) | `ocsf_class_uid`, `ocsf_activity_id`, `otel_operation_name` |
| Occurrence | `time`, `duration_ms` |
| Identity | `actor_id`, `actor_type` |
| Context | `component`, `environment`, `resource`, `message` |
| Correlation | `trace_id`, `span_id`, `parent_span_id`, `session_id` |
| Compliance | `policy_tags` |
| Metadata | `metadata` (`schema_version`, `product_name`, `product_version`, `vendor_name`) |
| Payload (one of) | `genai` (`GenAIPayload`), `mcp` (`MCPPayload`), `data` (free-form `Struct`) |
| Audit trail | `client_id`, `client_version`, `server_id`, `server_version`, `request_size_bytes`, `response_size_bytes`, `geo_region` |

### EventType

| Range | Events |
|---|---|
| Traditional (1-12) | `EVENT_LOGIN`, `EVENT_LOGOUT`, `EVENT_FILE_ACCESS`, `EVENT_POLICY_CHANGE`, `EVENT_PRIVILEGE_USE`, `EVENT_CONFIG_CHANGE`, `EVENT_DATA_EXPORT`, `EVENT_NETWORK_CONNECTION`, `EVENT_PROCESS_START`, `EVENT_PROCESS_STOP`, `EVENT_USER_MANAGEMENT`, `EVENT_RESOURCE_ACCESS` |
| AI / agent (20-26) | `EVENT_TOOL_INVOCATION`, `EVENT_MODEL_INFERENCE`, `EVENT_AGENT_DECISION`, `EVENT_DELEGATION`, `EVENT_CONTEXT_ACCESS`, `EVENT_PROMPT_EXECUTION`, `EVENT_GUARDRAIL_CHECK` |
| MCP (30-42) | `EVENT_MCP_INITIALIZE`, `EVENT_MCP_INITIALIZED`, `EVENT_MCP_PING`, `EVENT_MCP_SHUTDOWN`, `EVENT_TOOL_LIST`, `EVENT_RESOURCE_LIST`, `EVENT_PROMPT_LIST`, `EVENT_RESOURCE_READ`, `EVENT_SAMPLING_REQUEST`, `EVENT_SAMPLING_RESPONSE`, `EVENT_TRANSPORT_CONNECT`, `EVENT_TRANSPORT_DISCONNECT`, `EVENT_TRANSPORT_ERROR` |

Each maps to an OCSF 1.3.0 class and activity, and where one applies an OTel
`gen_ai.operation.name` and `mcp.method.name`; see
[`mappings/`](mappings/standards/).

### Severity

[RFC 5424](https://datatracker.ietf.org/doc/html/rfc5424) levels numbered
upward: `SEVERITY_DEBUG` (1), `INFO` (2), `NOTICE` (3), `WARNING` (4),
`ERROR` (5), `CRITICAL` (6), `ALERT` (7), `EMERGENCY` (8). These are not
OCSF `severity_id` values; convert with `get_ocsf_severity_id()`.

### Outcome

`OUTCOME_SUCCESS` (1), `OUTCOME_FAILURE_UNAUTHORIZED` (2, authentication
failed), `OUTCOME_FAILURE_DENIED` (3, authorization failed),
`OUTCOME_FAILURE_ERROR` (4), `OUTCOME_OTHER` (99). Every `FAILURE_*` value
exports as OCSF `status_id` 2.

### Sensitivity

Matches OCSF `confidentiality_id`: `SENSITIVITY_PUBLIC` (1),
`SENSITIVITY_CONFIDENTIAL` (2), `SENSITIVITY_SECRET` (3),
`SENSITIVITY_TOP_SECRET` (4), plus `SENSITIVITY_PUBLIC_INTERNAL` (10), which
exports as 1.

---

## Usage

### Log an MCP tool call

```python
from lokryn_compliance_log import (
    EVENT_TOOL_INVOCATION,
    OUTCOME_SUCCESS,
    SENSITIVITY_CONFIDENTIAL,
    SEVERITY_INFO,
    MCPPayload,
    new_log_request,
    problems,
)

record = new_log_request(
    EVENT_TOOL_INVOCATION,
    outcome=OUTCOME_SUCCESS,
    severity=SEVERITY_INFO,
    sensitivity=SENSITIVITY_CONFIDENTIAL,
    actor_id="agent-001",
    actor_type="agent",
    component="mcp-client",
    environment="production",
    resource="tools/database_query",
    message="Executed database query tool",
    policy_tags=["SOC2", "data-access"],
    mcp=MCPPayload(tool_name="database_query", protocol_version="2025-11-25"),
)
record.mcp.tool_arguments.update({"query": "SELECT count(*) FROM users"})

assert problems(record) == []          # complete enough to be audit evidence
assert record.ocsf_class_uid == 6003   # API Activity, filled by new_log_request
data = record.SerializeToString()
```

`new_log_request()` sets `time` (now, UTC), a UUIDv7 `event_id`, the derived
OCSF/OTel fields, `mcp.method` for MCP events, and `metadata.schema_version`. For a record built another way, call
`stamp(record)` before writing it.

### Log a guardrail block

```python
from lokryn_compliance_log import (
    EVENT_GUARDRAIL_CHECK,
    OUTCOME_FAILURE_DENIED,
    SENSITIVITY_SECRET,
    SEVERITY_WARNING,
    new_log_request,
)

record = new_log_request(
    EVENT_GUARDRAIL_CHECK,
    outcome=OUTCOME_FAILURE_DENIED,
    severity=SEVERITY_WARNING,
    sensitivity=SENSITIVITY_SECRET,
    actor_id="agent-001",
    component="safety-filter",
    resource="guardrails/pii-detection",
    message="PII detected in agent output, blocked",
    policy_tags=["PII", "HIPAA"],
)
record.data.update({"rule": "ssn-pattern", "action": "block"})
```

### Log a model call

```python
from lokryn_compliance_log import (
    EVENT_MODEL_INFERENCE,
    OUTCOME_SUCCESS,
    GenAIPayload,
    new_log_request,
)

record = new_log_request(
    EVENT_MODEL_INFERENCE,
    outcome=OUTCOME_SUCCESS,
    actor_id="agent-001",
    duration_ms=1250,
    genai=GenAIPayload(
        model="claude-opus-5-5",
        provider="anthropic",
        input_tokens=1250,
        output_tokens=420,
        finish_reason="end_turn",
    ),
)
assert record.otel_operation_name == "chat"
```

### Export to OCSF

```python
from lokryn_compliance_log import (
    EVENT_LOGIN,
    OUTCOME_FAILURE_UNAUTHORIZED,
    SEVERITY_WARNING,
    get_ocsf_severity_id,
    get_ocsf_status_id,
    new_log_request,
)

record = new_log_request(
    EVENT_LOGIN, outcome=OUTCOME_FAILURE_UNAUTHORIZED, severity=SEVERITY_WARNING, actor_id="u-1"
)
ocsf = {
    "class_uid": record.ocsf_class_uid,
    "activity_id": record.ocsf_activity_id,
    "category_uid": record.ocsf_class_uid // 1000,
    "type_uid": record.ocsf_class_uid * 100 + record.ocsf_activity_id,
    "severity_id": get_ocsf_severity_id(record.severity),
    "status_id": get_ocsf_status_id(record.outcome),
    "time": record.time.ToMilliseconds(),
    "actor": {"user": {"uid": record.actor_id}},
}
assert (ocsf["type_uid"], ocsf["severity_id"], ocsf["status_id"]) == (300201, 3, 2)
```

Complete records in JSON are in [`examples/`](examples/); field-by-field
mappings for OCSF, OTel GenAI, Elastic ECS and Splunk CIM, plus platform
notes, are in [`mappings/`](mappings/).

---

## Why this schema?

### For compliance teams

- Covers the events SOC 2, HIPAA and PCI audits ask about
- Sensitivity levels match OCSF data classification
- Policy tags let you filter by compliance framework
- Outcome tracking shows attempted vs. successful actions

### For AI/agent systems

- First-class tool calls, model inference, delegation and guardrail events
- MCP lifecycle and operations, aligned with the OTel MCP conventions
- Trace/span correlation for delegation chains (agent → sub-agent → tool)

### For developers

- One `.proto`, any language
- Exports to OCSF, OTel, ECS and Splunk CIM with documented, tested mappings
- Every mapping is checked against the published standard in CI

---

## Ecosystem

- **[mcp-log](https://github.com/lokryn-llc/mcp-log)**: MCP client wrapper that writes these records
- **[merkle-tree](https://github.com/lokryn-llc/merkle-tree)** and
  **[pipe-audit](https://github.com/lokryn-llc/pipe-audit)**: hash-chained,
  signed ledgers for making a log of these records tamper-evident

---

## License
Apache License
Version 2.0, January 2004
http://www.apache.org/licenses/
https://www.apache.org/licenses/LICENSE-2.0.txt
---

## Contributing

Issues and PRs welcome. For significant changes, open an issue first to discuss.

---

## About Lokryn

Blue collar data tools for SMBs. Compliance-ready. No bloat. Fair pricing.

[lokryn.com](https://lokryn.com)
