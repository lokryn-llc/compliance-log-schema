# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- **OCSF target moved from 1.3.0 to 1.10.0.** `tests/reference/ocsf.json`
  is re-vendored; the corrected 0.3.0 mappings all still resolve, and a test
  now rejects classes OCSF marks deprecated.
- `EVENT_USER_MANAGEMENT` maps to User Management (3007/1 Create): Account
  Change (3001) is deprecated since OCSF 1.9.

### Added

- `to_ocsf()` fills the OCSF 1.10 AI Operation profile for AI and MCP
  events: `ai_model` (model + provider), `message_context` (token counts),
  `ai_capability` (the MCP tool, resource or prompt, with `source_id` MCP),
  and `ai_agent` when the actor is an agent.

## [0.3.0] - 2026-12-10

Includes the unreleased 0.2.1 fixes below; 0.2.1 was never published.

### Changed

- README rewritten for the current schema. Every example used `LogEntry`,
  a `payload` bytes field and sensitivity names removed in 0.2.0, so none
  of them ran.
- Requires Python 3.10+ (3.9 is end of life and was never tested in CI).
- **OCSF event mappings corrected against OCSF 1.3.0.** 14 of the 32 event
  types pointed at a class that does not exist under that number, or at the
  wrong activity. Records written with the old `ocsf_class_uid` /
  `ocsf_activity_id` can be fixed at export time from `event_type`.
  - `EVENT_FILE_ACCESS`: 4010/1 (Network File Activity: Upload) → 1001/2 (File System Activity: Read)
  - `EVENT_POLICY_CHANGE`: 5001/2 (Device Inventory Info) → 6003/3 (API Activity: Update)
  - `EVENT_PRIVILEGE_USE`: 3002/3 (Authentication: Authentication Ticket) → 3003/1 (Authorize Session: Assign Privileges)
  - `EVENT_CONFIG_CHANGE`: 5002/1 (Device Config State) → 6003/3 (API Activity: Update)
  - `EVENT_DATA_EXPORT`: 3005/5 (User Access Management, no activity 5) → 6005/1 (Datastore Activity: Read)
  - `EVENT_CONTEXT_ACCESS`: 3005/1 → 6005/1 (Datastore Activity: Read)
  - `EVENT_GUARDRAIL_CHECK`: 5001/1 → 2004/1 (Detection Finding: Create)
  - `EVENT_RESOURCE_ACCESS`, `EVENT_MCP_PING`, `EVENT_TOOL_LIST`, `EVENT_RESOURCE_LIST`,
    `EVENT_PROMPT_LIST`: API Activity 3 (Update) → 2 (Read)
  - `EVENT_RESOURCE_READ`: 3005/1 → 6003/2 (API Activity: Read)
  - `EVENT_TRANSPORT_ERROR`: Network Activity 5 (Refuse) → 4 (Fail)
- **OTel operation names.** `EVENT_CONTEXT_ACCESS` is `retrieval` (was
  `embeddings`); `EVENT_MCP_INITIALIZE` / `EVENT_MCP_INITIALIZED` no longer
  claim `create_agent`. MCP events map to `mcp.method.name` instead.
- OTel field mappings: `gen_ai.provider.name` (was `gen_ai.system`),
  `deployment.environment.name`, `gen_ai.response.time_to_first_chunk`;
  dropped `gen_ai.usage.total_tokens`, which OTel does not define.
- OCSF field mappings: `time` exports as epoch milliseconds, `environment`
  goes to `metadata.labels` (OCSF has no environment field), and exporters
  set `category_uid` and `type_uid`.
- ECS field mappings: `parent_span_id`, `session_id`, `client_id` and
  `server_id` go to `labels.*` (the targets did not exist in ECS 8.17).

### Added

- `LogRequest.event_id` (field 32): a unique id per record, UUIDv7 by
  default, for de-duplication and for ledgers or other records to point at.
  Exports as OCSF `metadata.uid` and ECS `event.id`.
- `MCPPayload.method` (field 11): the MCP JSON-RPC method, exported as OTel
  `mcp.method.name`.
- `stamp()` fills `event_id` (new `uuid7()`) and `mcp.method` when empty;
  `problems()` reports a missing `event_id`.
- The release workflow pushes the module to the Buf Schema Registry
  (`buf.build/lokryn/compliance-log-schema`) when a `BUF_TOKEN` secret is set.
- Reference exporters `to_ocsf()` (OCSF 1.3.0 event) and
  `to_otel_attributes()` (OTel GenAI/MCP span attributes). Tests check every
  name they emit against the vendored standards.
- `get_ocsf_severity_id()` / `SEVERITY_TO_OCSF_SEVERITY`. Lokryn severity
  was documented as matching OCSF `severity_id` 1-8 exactly; OCSF only has
  1 Informational to 6 Fatal, so a straight copy exported INFO as "Low" and
  ERROR as "Critical".
- `get_mcp_method_name()` / `MCP_METHOD_NAMES`: EventType → OTel
  `mcp.method.name`.
- `MCPPayload.prompt_name` (12) and `prompt_arguments` (13) for
  `prompts/get`, which previously had nowhere to go except `tool_arguments`.
- `new_log_request()`, `stamp()` and `problems()`: build a record with the
  derived OCSF/OTel fields, `time` and `metadata.schema_version` filled, and
  check it is complete before writing. `SCHEMA_VERSION` is the package
  version, so a stored record says which mapping table stamped it.
- Round-trip tests (Hypothesis): any `LogRequest` survives binary, both JSON
  spellings and text format; Python-written bytes decode and re-encode
  identically through `protoc` (C++); `tests/golden/` pins the wire bytes of
  every example.
- README Python snippets are executed by the test suite.
- CI: Python 3.10/3.12/3.14, a job pinned to the `protobuf==6.33.2` floor,
  `buf format`, and `buf breaking` against the latest release tag as well as
  `main`.
- `tests/test_standards.py` checks every OCSF class, activity, enum value and
  field path, every OTel attribute and operation name, and every ECS field
  against snapshots of the upstream schemas (`tests/reference/`, rebuilt by
  `scripts/vendor_reference.py`).

## [0.2.1] - never released (folded into 0.3.0)

### Fixed

- Require `protobuf>=6.33.2`. The generated module is stamped with gencode
  6.33.2 and raised `VersionError` on import with any older runtime, even
  though the package declared `protobuf>=4.0`.
- Stop shipping compiled `__pycache__` files in the repository.

### Added

- Test suite: generated code matches `proto/logentry.proto`, every event type
  has an OCSF/OTel mapping, every example parses strictly as a `LogRequest`
  and agrees with the mappings, and the mapping JSON files reference real
  event types. CI runs it on every pull request.

## [0.2.0] - 2025-12-25

### Added

- **MCP (Model Context Protocol) Events** - First-class support for MCP lifecycle and operations:
  - `EVENT_MCP_INITIALIZE`, `EVENT_MCP_INITIALIZED`, `EVENT_MCP_PING`, `EVENT_MCP_SHUTDOWN`
  - `EVENT_TOOL_LIST`, `EVENT_RESOURCE_LIST`, `EVENT_PROMPT_LIST`, `EVENT_RESOURCE_READ`
  - `EVENT_SAMPLING_REQUEST`, `EVENT_SAMPLING_RESPONSE`
  - `EVENT_TRANSPORT_CONNECT`, `EVENT_TRANSPORT_DISCONNECT`, `EVENT_TRANSPORT_ERROR`

- **GenAI Payload** - Structured payload for LLM operations:
  - Model identification (model, provider)
  - Token usage tracking (input, output, total)
  - Request parameters (temperature, max_tokens, top_p)
  - Response metadata (finish_reason, time_to_first_token_ms)
  - Message and tool call logging

- **MCP Payload** - Structured payload for MCP operations:
  - Protocol version and request tracking
  - Tool invocation with arguments and results
  - Resource operations with URI and MIME type
  - Sampling support (nested GenAI payload)
  - Capability negotiation

- **Pre-translated Export Fields** - Zero-cost export to OCSF and OTel:
  - `ocsf_class_uid` and `ocsf_activity_id` for OCSF export
  - `otel_operation_name` for OTel GenAI semantic conventions

- **Correlation Fields** - Distributed tracing support:
  - `trace_id`, `span_id`, `parent_span_id`
  - `session_id` for conversation tracking

- **Python Mapping Helpers**:
  - `get_mapping()` - Get OCSF/OTel values for an EventType
  - `get_ocsf_values()` - Get class_uid and activity_id
  - `get_otel_operation_name()` - Get OTel GenAI operation name
  - `EVENT_TYPE_MAPPINGS` - Complete mapping dictionary

- **Standard Mappings Documentation**:
  - OCSF v1.3.0 field and event type mappings
  - OTel GenAI v1.37.0 semantic conventions
  - Elastic ECS v8.17 mappings
  - Splunk CIM v6.1 mappings

- **Platform Integration Guides**:
  - AWS Security Lake
  - Datadog
  - Elasticsearch
  - Splunk Enterprise
  - Google Chronicle
  - Microsoft Sentinel

### Changed

- Renamed `LogEntry` to `LogRequest` for clarity
- Reorganized EventType enum values:
  - Traditional events: 1-12
  - AI/Agent events: 20-26
  - MCP events: 30-42
- Updated Sensitivity enum to align with OCSF confidentiality_id (0-4)
- Updated Outcome enum: replaced `OUTCOME_PARTIAL` with `OUTCOME_OTHER` (99)

## [0.1.0] - 2024-12-24

### Added

- Initial release
- Core `LogEntry` message with 11 fields
- EventType enum with traditional audit events (LOGIN, LOGOUT, FILE_ACCESS, etc.)
- AI/Agent event types (TOOL_INVOCATION, MODEL_INFERENCE, AGENT_DECISION, etc.)
- Severity levels following RFC 5424 syslog
- Outcome tracking (SUCCESS, FAILURE_UNAUTHORIZED, FAILURE_DENIED, FAILURE_ERROR)
- Sensitivity classification (PUBLIC, INTERNAL, CONFIDENTIAL, RESTRICTED, HIGHLY_RESTRICTED)
- Policy tags for compliance framework tagging
- PyPI package: `lokryn-compliance-log`
- Buf module: `buf.build/lokryn/compliance-log-schema`
