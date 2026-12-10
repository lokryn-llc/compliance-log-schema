# OCSF (Open Cybersecurity Schema Framework) Mapping

## Overview

Maps Lokryn compliance log schema to OCSF v1.10.0.

**Target Version:** 1.10.0
**Reference:** https://schema.ocsf.io/

## Design Principles

- Lokryn fields are canonical
- OCSF values are pre-translated and stored at write time (`ocsf_class_uid`, `ocsf_activity_id`)
- Export is mostly field renames; severity, time and environment need the small transforms below

## Key Mappings

### Event types
`event_type_mapping.json` (and `mappings.py`) map each EventType to an OCSF
1.10.0 class and activity. `tests/test_standards.py` checks every class,
activity, enum value and field path against a snapshot of the OCSF 1.10.0
schema in `tests/reference/ocsf.json`.

### AI Operation profile
For AI and MCP events, `to_ocsf()` adds the OCSF 1.10 `ai_operation`
profile: `ai_model`, `message_context` (token counts), `ai_capability` (the
MCP tool, resource or prompt, `source_id` 1 = MCP) and `ai_agent`.

### Severity
Lokryn severity is RFC 5424 numbered upward (DEBUG=1 … EMERGENCY=8). It does
**not** line up with OCSF `severity_id` (1 Informational … 6 Fatal); convert
with `get_ocsf_severity_id()`:

| Lokryn | OCSF severity_id |
|---|---|
| DEBUG, INFO | 1 Informational |
| NOTICE | 2 Low |
| WARNING | 3 Medium |
| ERROR | 4 High |
| CRITICAL, ALERT | 5 Critical |
| EMERGENCY | 6 Fatal |

### Time
OCSF `time` is epoch milliseconds, not an RFC 3339 string. Exporters also
set the required `category_uid` (class_uid // 1000) and `type_uid`
(class_uid × 100 + activity_id).

### Outcome
Lokryn uses granular failure types. Export rule:
- `OUTCOME_SUCCESS` → OCSF `status_id: 1`
- `OUTCOME_FAILURE_*` (prefix match) → OCSF `status_id: 2`
- `OUTCOME_OTHER` → OCSF `status_id: 99`

### Sensitivity
Lokryn sensitivity values 0-4 align exactly with OCSF `confidentiality_id`.
- `SENSITIVITY_PUBLIC_INTERNAL` (10) → OCSF `confidentiality_id: 1` (via prefix rule)

## Files

- `field_mapping.json` - Lokryn field → OCSF field mappings
- `event_type_mapping.json` - EventType → class_uid/activity_id mappings
- `examples/` - Side-by-side JSON examples

## Usage with AWS Security Lake

AWS Security Lake uses OCSF natively. See `../platforms/aws-security-lake/` for specific integration details.

## Usage with Google Chronicle

Google Chronicle supports OCSF ingestion. See `../platforms/google-chronicle/` for specific integration details.
