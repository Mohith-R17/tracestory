# TraceStory Python Client SDK Guide

The `tracestory_sdk` package is a lightweight, zero-dependency helper client that makes it easy for other Python applications to submit transaction traces directly to the TraceStory server.

---

## What is the TraceStory SDK?

It is a thin wrapper around the TraceStory HTTP ingestion API. Instead of requiring developers to manually build HTTP requests, format JSON payloads, handle socket connections, and parse FastAPI validation errors, the SDK exposes a simple class-based API:

### Without SDK
```
Python App ──► (HTTP POST /api/ingest with JSON payload, urllib/requests setup) ──► TraceStory API
```

### With SDK
```
Python App ──► TraceStory.send_trace(spans) ──► TraceStory SDK ──► TraceStory API
```

> [!NOTE]
> The SDK does **NOT** handle trace classification, AI summaries, timeline generation, or database operations. The SDK remains thin and decoupled: all classification and intelligence logic is managed by the TraceStory backend. It communicates purely over HTTP/JSON and does **NOT** directly access the PostgreSQL database.

---

## Installation & Local Setup

Since the SDK is hosted locally within this project repository, you can consume it in other local applications by adding it to your `PYTHONPATH` or installing it in editable mode.

### Option 1: Set PYTHONPATH (Simplest for Local Run)
Set the environment variable pointing to the root of the `tracestory` repository:
```bash
# On Linux / macOS / WSL
export PYTHONPATH="/path/to/tracestory"

# On Windows PowerShell
$env:PYTHONPATH="/path/to/tracestory"
```

### Option 2: Local Editable Install
If you have a separate Python environment and want to link the SDK, install it using `pip` directly from the project directory:
```bash
pip install -e /path/to/tracestory
```

---

## Client Usage

### 1. Basic Ingestion
Import the client, initialize it with your server's host URL, and send a list of spans:

```python
from tracestory_sdk import TraceStory, TraceStoryError

# Initialize the client pointing to the TraceStory server
client = TraceStory("http://localhost:8000")  # reads TRACESTORY_API_KEY privately from environment

# Build a list of spans representing the request timeline
spans = [
    {
        "trace_id": "req-payment-101",
        "span_id": "span-gw-1",
        "parent_id": None,
        "service_name": "api-gateway",
        "operation_name": "POST /api/v1/charge",
        "duration_ms": 250.0,
        "status": "OK",
        "attributes": {"client.platform": "web"}
    },
    {
        "trace_id": "req-payment-101",
        "span_id": "span-pay-2",
        "parent_id": "span-gw-1",
        "service_name": "payment-service",
        "operation_name": "process_card",
        "duration_ms": 190.5,
        "status": "OK"
    }
]

try:
    # Send trace spans
    response = client.send_trace(spans)
    print(f"Ingested successfully: {response['message']}")
    print(f"Auto-classified category: {response['category']}")
except TraceStoryError as e:
    # Handles HTTP errors (like 4xx validation errors) with readable details
    print(f"API Error ({e.status_code}): {e.message}")
except Exception as e:
    # Handles networking or connection errors
    print(f"Connection Failed: {e}")
```

### 2. Client-Side Validations
To prevent unnecessary network calls, the SDK validates basic parameters before sending the HTTP request:
*   `spans` must be a non-empty `list`.
*   Each span must be a `dict`.
*   Each span must contain all required tracing keys: `trace_id`, `span_id`, `service_name`, `operation_name`, `duration_ms`, and `status`.

Failure to meet these client-side validations raises standard Python `TypeError` or `ValueError` exceptions immediately.

## Asynchronous submission and bounded polling (SDK 0.2)

The original TraceStory(base_url).send_trace(spans) method remains synchronous for deterministic
analysis/fallback and keeps its response keys. Optional enrichment runs through the outbox.
The constructor accepts a positive timeout (default 30 seconds) and optional `api_key` third
argument. If omitted, it reads `TRACESTORY_API_KEY` from the client's private environment and
sends a Bearer header. Existing code needs no signature change; hosted calls must now configure
credentials. The package now
has pyproject.toml metadata, so the editable-install instruction above is supported.

```python
from tracestory_sdk import TraceStory

client = TraceStory("http://localhost:8000", timeout=30)  # TRACESTORY_API_KEY from environment
accepted = client.submit_trace(
    spans,
    idempotency_key="retain-this-key-across-network-retries",
    completed_trace_ids=["trace-1"],
)
request_status = client.get_ingestion(accepted["ingestion_id"])
finished = client.wait_for_ingestion(accepted["ingestion_id"], timeout=120, interval=1)
trace_status = client.get_processing("trace-1")
```

submit_trace() returns durable acceptance, not completed processing. completed_trace_ids is
optional; omit it for partial span batches. If no key is provided, the SDK generates one for
that call. Supply and retain a key yourself when retrying after an ambiguous network failure.
No automatic transport retries are hidden in the SDK.

wait_for_ingestion returns on COMPLETED or FAILED and raises TimeoutError when its bounded
polling deadline is exhausted. Each polling HTTP request is limited to the remaining budget.
urllib timeouts are socket-operation budgets, not a strict total wall-clock deadline against
a trickling server. Very large legacy multi-trace calls can still exceed a client timeout;
prefer asynchronous submission for those workloads. The default removes synchronous optional
summary/explanation provider calls from the legacy wait, but is not a universal processing SLA.
Request completion means deterministic analysis/fallback is available for the submitted
revisions; optional Groq enrichment can continue. Use get_processing to inspect enrichment,
source, revision, partial-trace status, and failures. The SDK never accesses PostgreSQL or Redis.
