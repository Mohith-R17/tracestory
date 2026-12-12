# TraceStory Integration Guide

This guide describes how to integrate external applications with TraceStory's HTTP ingestion engine. By sending tracing payloads to the ingestion API, your system can leverage TraceStory's automated AI classification, natural language summaries, and professional observability dashboard.

---

## Ingestion Endpoint

```http
POST /api/ingest
```

*   **Headers**: `Content-Type: application/json`
*   **Protocol**: HTTP/1.1 or HTTP/2
*   **Authorization**: `Authorization: Bearer <key>` or `X-API-Key: <key>` is required on all
    `/api` routes. Only explicit native loopback development mode permits a bypass. See
    [credential configuration and rotation](deployment.md#access-operation-and-release-sequence).

---

## Request Format

Telemetry is submitted as a list of span objects wrapped in a root `"spans"` array. This layout allows you to send multiple spans from one or more traces in a single request.

### Example JSON Payload
```json
{
  "spans": [
    {
      "trace_id": "req-banking-1002",
      "span_id": "span-gateway-1",
      "parent_id": null,
      "service_name": "api-gateway",
      "operation_name": "POST /api/v1/transfer",
      "duration_ms": 320.5,
      "status": "OK",
      "attributes": {
        "http.method": "POST",
        "client.ip": "192.168.1.45"
      }
    },
    {
      "trace_id": "req-banking-1002",
      "span_id": "span-ledger-2",
      "parent_id": "span-gateway-1",
      "service_name": "ledger-service",
      "operation_name": "record_transaction",
      "duration_ms": 185.2,
      "status": "OK",
      "attributes": {
        "amount": 250,
        "currency": "USD"
      }
    }
  ]
}
```

### Fields Explanation
*   **`trace_id`** (String, Required): A unique string identifying the complete request lifecycle. All spans participating in the same request chain must share the same `trace_id`.
*   **`span_id`** (String, Required): A unique identifier for this specific operation/unit of work.
*   **`parent_id`** (String or Null, Required/Optional): The `span_id` of the parent operation that triggered this span. Set to `null` for the root span (entrypoint).
*   **`service_name`** (String, Required): The name of the microservice executing the operation (e.g., `ledger-service`).
*   **`operation_name`** (String, Required): The name of the specific method, query, or API path (e.g., `record_transaction`).
*   **`duration_ms`** (Float, Required): Finite and nonnegative, at most MAX_SPAN_DURATION_MS
    (default 24 hours). Total stored trace duration must remain finite and within MAX_TRACE_DURATION_MS.
*   **`status`** (String, Required): The completion status. Must be one of `OK`, `ERROR`, or `UNSET` (validated case-insensitively).
*   **`attributes`** (Object, Optional): Bounded metadata tags used by deterministic analysis.
    Raw attributes are omitted from provider prompts.
*   **`category`** (String, Optional): An override category (e.g., `banking`, `food`, `retail`). If omitted, TraceStory automatically classifies it.

### How Parent-Child Spans & Timelines Work
Spans form a nested execution tree using the `parent_id` link:

```
api-gateway (Root Span: parent_id = null)
   ├── auth-service (Child Span: parent_id = api-gateway)
   └── ledger-service (Child Span: parent_id = api-gateway)
          └── database (Grandchild Span: parent_id = ledger-service)
```

By linking spans via `parent_id`, the TraceStory dashboard can build a Gantt-style tree timeline showing sequence, depth, and duration metrics.

### Batch and Multi-Trace Submission
*   **Multiple Spans in One Trace**: Submit all spans with the same `trace_id` inside the `spans` array.
*   **Multiple Separate Traces**: You can submit spans belonging to different traces in the same payload by specifying different `trace_id` values on the spans.

---

## Response Format

The API returns a JSON object confirming ingestion status and the calculated trace category.

### Success Response (HTTP 200)
```json
{
  "message": "2 spans ingested successfully",
  "category": "banking"
}
```

### Validation Error Response (HTTP 422)
If any field constraints fail (e.g. negative duration, invalid status, missing trace ID), the backend returns a structured 422 error list:
```json
{
  "detail": [
    {
      "loc": ["body", "spans", 0, "duration_ms"],
      "msg": "Input should be greater than or equal to 0",
      "type": "greater_than_equal"
    }
  ]
}
```

---

## Ingestion Code Examples

### cURL Example
```bash
curl -X POST http://localhost:8000/api/ingest \
  -H "Content-Type: application/json" \
  -d '{
    "spans": [
      {
        "trace_id": "curl-trace-101",
        "span_id": "span-curl-1",
        "parent_id": null,
        "service_name": "curl-client",
        "operation_name": "ping",
        "duration_ms": 15.4,
        "status": "OK",
        "attributes": {"agent": "curl"}
      }
    ]
  }'
```

### Python Example
```python
import urllib.request
import json

payload = {
    "spans": [
        {
            "trace_id": "external-trace-202",
            "span_id": "span-py-1",
            "parent_id": None,
            "service_name": "python-app",
            "operation_name": "run_process",
            "duration_ms": 125.0,
            "status": "OK"
        }
    ]
}

req = urllib.request.Request(
    "http://localhost:8000/api/ingest",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"}
)

try:
    with urllib.request.urlopen(req) as res:
        print(f"Status: {res.status}")
        print(res.read().decode())
except Exception as e:
    print(f"Error: {e}")
```

## Version 2 durable asynchronous ingestion

All legacy routes remain available. POST /api/ingest and POST /api/ingest/paste finish
deterministic processing/fallback synchronously and retain their existing success keys. Optional
summary/explanation enrichment runs through the durable outbox. Use POST /api/v2/ingest for
nonblocking acceptance; do not reinterpret legacy 200 responses as 202 responses.

```http
POST /api/v2/ingest
Content-Type: application/json
Authorization: Bearer <your-private-key>
Idempotency-Key: stable-client-generated-key
```

```json
{"spans":[{"span_id":"span-1","trace_id":"trace-1","service_name":"payment-service","operation_name":"charge","duration_ms":250,"status":"OK"}],"completed_trace_ids":["trace-1"]}
```

```json
{"ingestion_id":"generated-id","trace_ids":["trace-1"],"status":"ACCEPTED","status_url":"/api/ingestions/generated-id"}
```

The HTTP status is 202. Omit completed_trace_ids for fragmented streaming traces; the assembly
inactivity/max-window policy then applies. Root-span arrival alone does not close a trace.
Multiple trace IDs and identical duplicate spans are supported. Span IDs remain globally
unique. Changed content under an existing ID or reused key with different content returns
409. Invalid/empty input returns 422; oversized wire bodies return 413.

GET /api/ingestions/{ingestion_id} returns request status, timestamps, trace_ids, error_message,
and traces containing processing metadata. The request completes once deterministic analysis
covers its target revisions; Groq may still be running. GET /api/traces/{trace_id}/processing
returns independent stage states, data_revision, analysis_revision, analysis_outcome,
explanation_source, summary_source, enrichment_state, is_partial, and sanitized failure details.
Unknown request/processing records return 404. PostgreSQL is the source of these statuses.

A usable fallback counts as completed output. Continue polling enrichment_state if AI completion
matters; stop on COMPLETED/FAILED and bound the client polling budget. An enrichment failure
leaves deterministic RCA and fallback text intact. Completed healthy traces return performance
insights and do not require an incident record.

GET /api/traces adds optional processing metadata. Summary and incident reads for managed,
pending revisions report pending instead of executing AI in a read request. Managed summary
regeneration, including legacy trace adoption, retains the current summary while durably scheduling replacement work and returns
pending=true alongside the preserved summary key. Trace comparison remains available and
reports pending if either selected managed trace has not finished deterministic analysis.

See [architecture and recovery](async-architecture.md) and [deployment](deployment.md) for
limits, retry budgets, migrations, and worker startup. Old trace records without processing
metadata remain readable through the legacy fallback paths.

GET /api/incidents preserves historical rows with `analysis_revision`, `stale`, `current`,
`revision_known`, `evidence_status` and processing metadata. GET /api/traces includes
`historical_incident` while clearing current severity when evidence belongs to an older revision.
Do not interpret historical severity as the current result. A failed reanalysis remains visible.
Admission limits return HTTP 429 and Retry-After; invalid credentials return 401. Without valid
server credential configuration, protected routes return 503. `/health` and `/ready` are public
operational endpoints; readiness requires SQL schema/access configuration, not Redis.
