# TraceStory — Complete Project Documentation and Interview Revision Guide

This document serves as the master technical interview revision guide for the **TraceStory Observability AI** project. It details the architecture, workflows, data models, algorithms, deployment history, and interview preparation questions based *strictly* on the actual codebase implementation.

---

## PART 1 — PROJECT OVERVIEW

### 1. What is TraceStory?
TraceStory is an AI-powered distributed tracing and observability platform designed to translate complex microservice telemetry into plain-English diagnostics. 

### 2. What problem does it solve?
In distributed microservices, a single user request travels through many services. When a request fails or experiences a latency spike, developers are forced to manually parse unreadable, deeply nested JSON telemetry logs to locate the issue. TraceStory automatically correlates these logs, finds the bottleneck, and explains the root cause in plain English.

### 3. Who would use it?
Backend Engineers, Site Reliability Engineers (SREs), and DevOps professionals who need to quickly debug production incidents.

### 4. Why distributed tracing is useful
Traditional logging tracks isolated events per service. Distributed tracing passes a unique "Trace ID" across network boundaries, linking all related service operations into a single continuous timeline.

### 5. What a trace is
A collection of parent and child spans representing the complete end-to-end execution path of a single transaction or request.

### 6. What a span is
The basic building block of a trace. It represents a single unit of work (e.g., a database query, an authorization check, an external API call) containing a start/end time, metadata, and status.

### 7. What TraceStory adds beyond storing traces
Standard tools just store and visualize JSON. TraceStory adds **deterministic Root Cause Analysis (RCA)** to pinpoint the exact failing span, **Domain Classification** to route traces to specific dashboards, and **AI Summarization** using Large Language Models (LLMs) to write a narrative explanation of the failure.

### 8. Why TraceStory instead of existing observability tools?
TraceStory is a project focused on combining trace visualization with deterministic incident detection, RCA scoring, and LLM-assisted natural-language explanations in one workflow. It is not intended to replace mature observability platforms such as Datadog, Jaeger, Grafana, or OpenTelemetry. The project's focus is demonstrating how an observability pipeline can be extended with automated RCA and AI-assisted explanations.

### 9. Main features actually implemented
*   HTTP and SDK Trace Ingestion
*   Raw JSON Paste Ingestion
*   Domain Classification (Banking, Food, Retail, General)
*   Trace Timeline / Gantt Visualization
*   Side-by-Side Trace Comparison
*   Deterministic Incident Detection & RCA Scoring
*   AI-Generated Incident Explanations & Summaries

### 10. Current technology stack
*   **Backend**: Python, FastAPI
*   **Database**: PostgreSQL (via SQLAlchemy ORM)
*   **AI/LLM**: Groq API (`groq/compound-mini` model)
*   **Frontend**: React (SPA)
*   **Deployment**: Render (Web Service + Static Site + PostgreSQL)

### 11. A 30-second interview explanation
"TraceStory is an AI-powered distributed tracing platform that translates complex microservice traces into plain-English diagnostics. Apps ingest telemetry through our HTTP API or Python SDK with no third-party runtime dependencies. The FastAPI backend validates the data, classifies traces into business domains, runs a deterministic scoring algorithm to identify the root cause of failures, and generates natural-language incident summaries using Groq's LLM."

### 12. A 1-minute interview explanation
"TraceStory is an observability platform designed to simplify debugging in microservice architectures. Modern requests traverse multiple boundaries, producing unreadable JSON traces. TraceStory ingests this telemetry via an API or a custom Python SDK with no third-party runtime dependencies. The backend groups spans, validates data types using Pydantic, and routes traces to category dashboards. It then runs an incident detection engine checking for errors or latency regressions. If an anomaly is found, a scoring algorithm analyzes the trace tree to isolate the root cause span. Finally, an LLM summarizes the issue into a plain-English explanation, displayed on a professional, dark-themed React dashboard."

### 13. A detailed 2–3 minute explanation
"TraceStory is structured as a decoupled web application using Python, React, PostgreSQL, and Groq LLMs. On the ingestion path, client services send JSON arrays of spans to `/api/ingest` directly or using our `tracestory_sdk`. FastAPI validates this data using Pydantic models to ensure integrity and prevent invalid state. 

The ingestion pipeline first classifies the trace into a domain dashboard (like Banking or Retail) using keyword parsing and LLM fallbacks. Once valid spans are committed via SQLAlchemy to PostgreSQL, the system triggers Trace Summary generation using the LLM. Then, if the trace exhibits abnormal latency or error statuses, our RCA engine evaluates it. Spans are deterministically scored based on failure statuses, latency share, error attributes, and leaf node positions. The highest-scoring span is flagged as the root cause. 

The backend then queries Groq's LLM, providing details of the root cause span and trace timings to generate a concise plain-English explanation. If the LLM is rate-limited, the system seamlessly falls back to a rule-based parser. These summaries are cached in PostgreSQL. The React frontend pulls this data to render domain-specific views, timeline Gantt charts, metrics, and detailed root-cause explanation cards, significantly reducing time-to-resolution for developers."

---

## PART 2 — REQUIREMENTS

### CURRENT FUNCTIONAL REQUIREMENTS
*   **Trace Ingestion**: Accept spans via `POST /api/ingest` and `POST /api/ingest/paste`.
*   **SDK Ingestion**: Provide a Python SDK (`tracestory_sdk`) for programmatic ingestion.
*   **Trace Storage**: Persist traces in a relational database (PostgreSQL).
*   **Trace Retrieval**: Fetch lists of traces and detailed trace span hierarchies.
*   **Trace Visualization**: Display timelines in a React dashboard.
*   **Trace Comparison**: Compare two traces side-by-side.
*   **Category Filtering**: Route traces into domains (general, banking, food, retail).
*   **Incident Detection**: Flag traces violating latency thresholds or containing errors.
*   **Root Cause Analysis (RCA)**: Rank spans to identify the true bottleneck/failure.
*   **AI-Generated Summaries**: Translate traces and RCA results into English paragraphs.

### CURRENT NON-FUNCTIONAL REQUIREMENTS
*   **Reliability**: The system must gracefully fall back to deterministic string generation if the external LLM provider (Groq) is offline.
*   **Performance**: Core incident detection and RCA must be deterministic and fast, without blocking on LLM network calls for every trace.
*   **Maintainability**: Backend data models must be strictly validated at the HTTP boundary using Pydantic.

### FUTURE / NOT IMPLEMENTED REQUIREMENTS
*   Authentication / RBAC
*   Real-time trace streaming / WebSockets
*   Auto-instrumentation agents (currently manual/SDK based)
*   Distributed queuing (Kafka/RabbitMQ)

---

## PART 3 — HIGH-LEVEL DESIGN ⭐

```
 External Application / Python SDK
                │
                ▼
      Trace Ingestion (HTTP POST)
                │
                ▼
       FastAPI Backend Web Service
                │
      ┌─────────┼─────────┐
      ▼         ▼         ▼
Validation  Classification RCA / Incident 
(Pydantic)  (Rule/LLM)    Detection
                │
                ▼
           LLM Services (Groq)
                │
                ▼
            PostgreSQL (Render)
                │
                ▼
      React Dashboard (Static Site)
```

### Component Explanations:
*   **Python SDK**: A lightweight wrapper allowing developers to send traces programmatically. It sends HTTP POST requests to the backend.
*   **FastAPI Backend**: The core processing engine. It exposes API endpoints, orchestrates validation, routing, RCA scoring, and database persistence.
*   **PostgreSQL**: The relational database persisting spans, AI summaries, and incident records.
*   **LLM Services (Groq)**: Analyzes trace payloads and RCA results to generate plain-English narratives.
*   **React Dashboard**: A Single Page Application (SPA) providing the user interface for monitoring and debugging traces.

### Production Deployment Architecture (Render):
*   **React Static Site**: Hosted on Render as a static site, served directly to the user's browser. Communicates via HTTP to the backend.
*   **FastAPI Web Service**: Hosted on Render as a Python web service, exposing the `api/` endpoints.
*   **PostgreSQL**: A managed Render PostgreSQL database instance connected to the backend via `DATABASE_URL`.

---

## PART 4 — COMPLETE DATA FLOW ⭐⭐⭐

### A. Paste Trace Flow
1. **User** pastes a JSON array of spans into the React Paste Trace UI.
2. **React** sends a `POST` request to `/api/ingest/paste`.
3. **FastAPI** validates the payload against Pydantic models.
4. The trace is **classified** into a category.
5. Unique spans are saved to **PostgreSQL**.
6. The backend triggers **Trace Summary generation** and **Incident Detection/RCA**.
7. The backend returns a success response with the `trace_id`.
8. **React** redirects the user to the Trace Detail view.

### B. External HTTP Ingestion Flow
1. **External application** sends a `POST` request to `/api/ingest` with span telemetry.
2. **FastAPI backend** receives the payload.
3. **Pydantic** validates data types, string lengths, and status enums.
4. The backend **classifies** the trace into a category.
5. **PostgreSQL** persists the spans (ignoring existing `span_id` duplicates).
6. The backend runs LLM trace summary generation and deterministic RCA scoring synchronously.
6. The backend returns an HTTP 200 success message.

### C. Python SDK Flow
1. **Application** code creates a `TraceStory(url)` client instance.
2. The application calls `client.ingest([spans])`.
3. **TraceStory SDK** constructs a JSON payload and uses standard `urllib` to execute an HTTP POST request to the ingestion endpoint.
4. **Backend** processes and persists the data in **PostgreSQL**.

### D. Viewing a Trace Flow
1. User clicks a trace in the **React** UI.
2. React makes a `GET /api/traces/{id}` request.
3. **FastAPI** queries **PostgreSQL** for all spans associated with `trace_id`.
4. FastAPI groups spans hierarchically and retrieves the AI summary and incident data.
5. FastAPI returns the JSON response.
6. **React** renders the Gantt timeline, trace summary, and RCA Incident Drawer.

### E. Incident Flow
1. A **Trace** is ingested.
2. **Incident Detection** evaluates if total latency is high, latency is dominated by one span, or errors are present.
3. If abnormal, **Severity Determination** categorizes it (LOW, MEDIUM, HIGH, CRITICAL).
4. **RCA Service** deterministically scores every span in the trace to find the root cause.
5. An **LLM** generates an explanation of the root cause span.
6. An Incident record is saved to PostgreSQL.
7. The **React Incident UI** queries `/api/incidents` to display the active alert.

---

## PART 5 — LOW-LEVEL DESIGN ⭐⭐⭐

### Backend Structure

*   **`backend/main.py`**:
    *   *Responsibility*: Application entry point. Configures FastAPI, sets up CORS via `FRONTEND_ORIGIN`, creates DB tables using SQLAlchemy, and registers API routers.
*   **`backend/routers/ingest.py`**:
    *   *Responsibility*: Ingestion API logic.
    *   *Important classes*: `SpanInput`, `IngestRequest`.
    *   *Flow*: Runs Pydantic validation -> calls `classify_trace` -> dedupes spans & persists to DB -> calls `generate_summary` -> calls `evaluate_incident`.
*   **`backend/services/rca.py`**:
    *   *Responsibility*: Deterministic incident detection and scoring.
    *   *Functions*: `detect_incident`, `calculate_severity`, `calculate_rca`, `evaluate_incident`.
*   **`backend/services/summarizer.py`**:
    *   *Responsibility*: AI integration.
    *   *Dependencies*: `groq` client. Contains logic for classification, trace summarization, and rule-based fallback generation if the LLM fails.
*   **`backend/database.py`**:
    *   *Responsibility*: DB Connection management. Defines `get_db()` dependency generator and initializes the SQLAlchemy engine.

### Request Lifecycle Example (`POST /api/ingest`)
1. **HTTP Request** hits the `/api/ingest` route.
2. **Validation**: FastAPI injects the payload into the `IngestRequest` Pydantic model. If it fails (e.g. `duration_ms` is negative), FastAPI instantly returns a 422 Unprocessable Entity error.
3. **Business Logic**: Spans are iterated. Duplicates are checked. Classification functions are invoked.
4. **Database**: Valid spans are added to the SQLAlchemy session and committed.
5. **Response**: A JSON success message is returned.

### Pydantic Validation
*   **Models**: `SpanInput`
*   **Validations**: Ensures `span_id` and `trace_id` are `min_length=1`. Ensures `duration_ms` is `>= 0`. Validates that `status` is exactly one of `'OK', 'ERROR', 'UNSET'`.
*   **Why it matters**: It prevents malformed data from crashing the database or RCA algorithms downstream. The backend schema is the absolute source of truth.

### SQLAlchemy Usage
*   **How it is used**: SQLAlchemy is used as an Object Relational Mapper (ORM) to interact with PostgreSQL.
*   **Sessions**: `get_db()` yields a session for each request, ensuring connections are closed automatically.
*   **Models**: `Span`, `TraceSummary`, `Incident`.
*   **Relationships**: No hard `ForeignKey` constraints are currently enforced in the DB schema definitions; relationships are handled logically via indexed `trace_id` columns.

---

## PART 6 — DATABASE DESIGN ⭐⭐⭐

### CURRENT DATABASE DESIGN

**Database Technology**: PostgreSQL (Render managed instance)

**Tables / Models**:

1.  **`spans`**
    *   *Purpose*: Stores raw telemetry operations.
    *   *Important Columns*: `span_id` (PK, String), `trace_id` (String, Index), `parent_id` (String), `service_name`, `operation_name`, `duration_ms`, `status`, `category`.
2.  **`trace_summaries`**
    *   *Purpose*: Caches the AI-generated English narrative and aggregate metrics for a trace.
    *   *Important Columns*: `trace_id` (PK), `summary`, `root_service`, `total_duration_ms`, `has_error`, `category`.
3.  **`incidents`**
    *   *Purpose*: Stores RCA findings and severity levels for abnormal traces.
    *   *Important Columns*: `trace_id` (PK), `severity`, `title`, `root_cause_span_id`, `root_cause_service`, `root_cause_operation`, `reason`, `duration_ms`, `status`, `latency_percentage`, `explanation`.

**Why PostgreSQL?**:
Initially, SQLite was used. PostgreSQL was chosen for production because TraceStory is a centralized observability platform receiving concurrent trace POST requests from multiple external application servers. PostgreSQL handles high concurrency safely, whereas SQLite suffers from database locking under simultaneous writes.

### POSSIBLE FUTURE DATABASE IMPROVEMENTS (Not Implemented)
*   Adding explicit foreign key constraints (`ON DELETE CASCADE`).
*   Migrating to a time-series or columnar database like ClickHouse for large-scale analytical trace queries.
*   Implementing database partitioning by date for massive trace volumes.

---

## PART 7 — API DESIGN ⭐⭐⭐

Endpoints verified against the actual FastAPI codebase:

*   **`GET /api/traces`**: Returns a list of traces with aggregate metrics.
*   **`GET /api/traces/{id}`**: Returns all child spans and hierarchy data for a specific trace ID.
*   **`GET /api/summary/{id}`**: Fetches or generates the AI trace summary for a given trace.
*   **`POST /api/compare`**: Accepts a payload with `trace_id_a` and `trace_id_b`, returning a side-by-side comparison and AI-generated regression summary.
*   **`POST /api/ingest/paste`**: Same as standard ingest, but strictly processes UI-pasted trace telemetry and returns the `trace_id`.
*   **`POST /api/ingest`**: The primary ingestion endpoint. Accepts an array of spans, validates them, persists them, and triggers background processing.
*   **`GET /api/incidents`**: Returns a list of all detected incidents across the platform.
*   **`GET /api/incidents/{trace_id}`**: Retrieves specific RCA incident details for a single trace.
*   **`GET /health`**: Standard liveness probe returning `{"status": "ok"}`.

---

## PART 8 — TRACE AND SPAN DATA MODEL ⭐⭐⭐

TraceStory expects a flat array of spans. The exact `SpanInput` schema validated by Pydantic is:

*   `span_id` (str, required, length >= 1)
*   `trace_id` (str, required, length >= 1)
*   `parent_id` (str, optional)
*   `service_name` (str, required, length >= 1)
*   `operation_name` (str, required, length >= 1)
*   `duration_ms` (float, required, >= 0)
*   `status` (str, required: "OK", "ERROR", "UNSET")
*   `attributes` (dict, optional)
*   `category` (str, optional, defaults to "general")

**Relationships**:
A "trace" is logically constructed by finding all spans sharing the same `trace_id`. The exact hierarchical tree is built using `parent_id`. If `parent_id` is null/omitted, it is the root span.

**Valid Example**:
```json
{
  "spans": [
    {
      "trace_id": "tx-123",
      "span_id": "span-1",
      "service_name": "gateway",
      "operation_name": "HTTP GET",
      "duration_ms": 150.0,
      "status": "OK",
      "attributes": {"http.route": "/checkout"}
    }
  ]
}
```

---

## PART 9 — INCIDENT DETECTION AND RCA ⭐⭐⭐

This is the core differentiating logic of TraceStory. Located in `backend/services/rca.py`.

### 1. Incident Detection
A trace is flagged as an incident if it meets ANY of these deterministic rules:
*   **Error-based**: At least one span has `status == "ERROR"`.
*   **Latency Dominance**: A single span consumes $\ge 70\%$ of the trace's total duration AND total duration is $> 150ms$.
*   **High Total Latency**: Total duration is $> 1000ms$ AND is $> 1.5\times$ the category historical average, or absolute duration exceeds $1500ms$.

### 2. Severity Tiers
*   **CRITICAL**: Multiple errors + severe latency (max_pct $\ge 50\%$ or total $> 1500ms$).
*   **HIGH**: 1 error + max_pct $\ge 50\%$, or total duration $> 2500ms$ (or $> 2000ms$ if $> 2\times$ category average).
*   **MEDIUM**: Isolated error, or max_pct $\ge 70\%$ and total $> 500ms$.
*   **LOW**: Minor latency anomalies.

### 3. RCA Scoring
Once flagged as an incident, EVERY span is evaluated and scored to find the true root cause:
*   **Error status**: `+100` points
*   **Latency share**: `percentage * 50` points
*   **Error attributes**: `+20` points (if "error" or "exception" exists in attributes)
*   **Leaf Node**: `+10` points (If the span has no children, it means a downstream DB or external API is the likely bottleneck)
*   **Absolute Latency**: For spans $> 100ms$, adds `min(duration_ms / 100, 30)` points.

**Why deterministic?**
Using an LLM to detect incidents for *every single trace* is slow, expensive, and prone to hallucination. Deterministic rules ensure 100% reliable, fast detection and scoring. We only use the LLM at the very end to *explain* the deterministic finding.

---

## PART 10 — AI / LLM ARCHITECTURE ⭐⭐⭐

**Implementation**: TraceStory uses the Groq API (specifically the `groq/compound-mini` model) via the `groq` python client in `backend/services/summarizer.py`.

**What the LLM DOES**:
1.  **Trace Summaries**: Given a trace structure, it writes a 2-3 sentence paragraph explaining what happened.
2.  **RCA Explanations**: Given a deterministically identified root cause span, it writes a natural language explanation of the failure.
3.  **Trace Comparison**: Writes a paragraph comparing the performance of two traces.
4.  **Classification (Fallback)**: If keyword parsing fails, it assigns a domain category.

**What the LLM DOES NOT do**:
It does *not* detect incidents, and it does *not* calculate which span is the root cause. This architectural decision prevents hallucinations and saves massive compute costs.

**Resilience & Fallbacks**:
If the Groq API fails, rate limits, or times out (enforced 2.0s timeout in code), the backend catches the exception and generates a rule-based fallback string (e.g., `"The operation X in service Y contributed the most latency, taking Z ms."`).

---

## PART 11 — FRONTEND ARCHITECTURE

**Application Structure**: React Single Page Application (SPA).
*   **`App.js`**: Core router shell, manages the active view state (`currentView`).
*   **`Sidebar.js` & `TopBar.js`**: UI layout and navigation.
*   **`AllTraces.js`**: Renders the main table of traces, showing aggregates and severity badges.
*   **`TraceDetail.js`**: The most complex component. Renders the hierarchical Gantt chart timeline, the AI summary box, and the RCA Incident drawer.
*   **`PasteTrace.js`**: Form window for manual JSON ingestion.
*   **`CompareView.js`**: Dual-pane trace comparison UI.
*   **`IncidentsList.js`**: Dashboard dedicated to active incidents.

**API Communication**: The frontend uses `fetch` to communicate with the FastAPI backend URL (configured via `REACT_APP_API_URL`).

---

## PART 12 — PYTHON SDK

**Purpose**: Allows external Python applications to send telemetry to TraceStory without writing manual HTTP wrapper code.

**Implementation**:
Located in `tracestory_sdk/client.py`. The `TraceStory` class provides an `.ingest()` method.
It uses Python's standard `urllib.request` module. 

**Why no third-party runtime dependencies?**
By relying only on Python's standard-library modules like `urllib` and `json`, the SDK has no third-party runtime dependencies. Developers can install and use it in their apps without risking dependency conflicts with libraries like `requests` or `httpx`.

**Direct HTTP vs SDK**:
Direct HTTP requires the developer to format the JSON, manage headers, and handle HTTP response codes. The SDK wraps this into a simple method call and converts HTTP 422 validation errors into readable Python `TraceStoryError` exceptions.

---

## PART 13 — SECURITY

### Current Implementation
*   **Environment Variables**: `GROQ_API_KEY` and `DATABASE_URL` are strictly stored in `.env` or Render environment settings, never hardcoded.
*   **CORS Configuration**: The backend restricts cross-origin requests using `FRONTEND_ORIGIN` in `main.py`.
*   **Input Validation**: Pydantic validates the structure, types, and constraints of incoming request data before business logic and database operations.

### Future Improvements / Currently Not Implemented
*   Authentication / JWT / API Keys for ingestion endpoints.
*   Role-Based Access Control (RBAC) for the dashboard.
*   Rate limiting / Throttling on the API.

---

## PART 14 — ERROR HANDLING & RELIABILITY ⭐⭐

| Problem | Detection | Handling | Result |
| :--- | :--- | :--- | :--- |
| **Invalid Trace Payload** | Pydantic model validation failure during POST. | Backend immediately rejects the request. | Returns HTTP 422 Unprocessable Entity with exact missing fields. |
| **LLM Failure / Timeout** | `try...except` block catches Groq API timeout (2.0s limit) or rate limit. | Invokes `generate_fallback_summary` local python logic. | App returns a deterministic text string; user flow is uninterrupted. |
| **Duplicate Spans** | `existing = db.query(Span).filter...` detects identical `span_id`. | Skips inserting the span and continues loop. | Trace is ingested safely without primary key integrity crashes. |

---

## PART 15 — PERFORMANCE

### Current Performance Decisions
*   **Deterministic RCA**: RCA scoring uses simple O(N) loops over the span list, operating in milliseconds, rather than waiting seconds for an LLM to "think".
*   **LLM Timeouts**: The Groq client is configured with a strict `timeout=2.0` to ensure synchronous HTTP ingestion doesn't hang indefinitely if the AI provider is slow.
*   **Database Indexing**: The `trace_id` column on the `spans` table is indexed (`index=True` in `models.py`) to ensure fetching a specific trace's spans remains fast as the table grows.

### Future Performance Improvements (Not Implemented)
*   Batching trace insertions.
*   Moving AI summary generation to asynchronous background workers (e.g., Celery).
*   Implementing Redis caching for trace views.

---

## PART 16 — SCALABILITY ⭐⭐⭐

### Current Implementation Scale
TraceStory currently processes requests synchronously. When a trace is ingested, it is written to PostgreSQL, and the LLM API is called before returning the 200 OK response. This works perfectly for moderate prototyping workloads.

### Proposed Scaling Architecture (Future / If receiving 1 Million Traces)
If TraceStory were deployed at massive scale, the current architecture would bottleneck on synchronous ingestion and LLM generation. At much larger scale, I would consider introducing a durable queue and background workers. These are FUTURE improvements and NOT currently implemented:
1.  **Asynchronous Ingestion (Queues)**: Replace synchronous database writes with a durable ingestion queue (like Kafka or RabbitMQ). The `/api/ingest` endpoint would simply drop the payload on the queue and instantly return 200 OK.
2.  **Background Workers**: Deploy separate consumer worker services (like Celery) to pull traces from the queue, write them to PostgreSQL, and asynchronously call the Groq LLM.
3.  **Database Evolution**: Migrate from PostgreSQL to a columnar datastore like ClickHouse, which is optimized for time-series observability data and massive append-only workloads.
4.  **Horizontal Backend Scaling**: Deploy multiple instances of the FastAPI backend behind a Load Balancer.

---

## PART 17 — DEPLOYMENT & DEVOPS ⭐⭐⭐

TraceStory is deployed on **Render** using Infrastructure as Code (`render.yaml`).

**Architecture**:
*   `tracestory-frontend`: Render Static Site. Build command: `npm install && npm run build`. Publishes the `./build` directory. Uses `REACT_APP_API_URL` to point to the backend.
*   `tracestory-backend`: Render Python Web Service. Start command: `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`. Connected to the database via `DATABASE_URL`.
*   `tracestory-db-new`: Render PostgreSQL Free instance.

**Environment Variables**:
We use variables like `FRONTEND_ORIGIN` and `GROQ_API_KEY` so that secrets and environment-specific URLs are not hardcoded into the source code, allowing seamless transitions between local testing and production.

---

## PART 18 — PRODUCTION INCIDENT: RENDER DATABASE EXPIRATION ⭐⭐⭐

### Situation
The TraceStory production backend suddenly failed. The `tracestory-frontend` remained deployed, but API calls failed. 

### Task
I needed to diagnose the production outage, identify the root cause, and restore service without incurring infrastructure costs.

### Action
1. **Observation**: I checked the backend logs on Render and noticed database connection failures.
2. **Investigation**: Inspecting the Render dashboard revealed that the original Render Free PostgreSQL database (`tracestory-db`) had expired after its free trial period and was suspended.
3. **Resolution Strategy**: I could not upgrade to a paid plan. The solution was to provision a brand new free PostgreSQL instance and reconnect the backend.
4. **Execution**: I updated the `render.yaml` Blueprint. I added a new database resource named `tracestory-db-new` (Region: Oregon, Plan: Free). I updated the backend's `DATABASE_URL` environment variable injection to pull the connection string from `tracestory-db-new`. Crucially, I removed the old `tracestory-db` from the YAML but intentionally did *not* delete it in the Render UI, preserving its grace period for potential data recovery.
5. **Deployment**: I committed the `render.yaml` changes (Commit Hash: `3d651f7`) and pushed to `main`.

### Result
Render automatically synced the Blueprint, provisioned the new database, injected the new credentials into the backend, and redeployed. Service was restored. This was a production recovery/restoration without modifying application code.

---

## PART 19 — TESTING & DEBUGGING ⭐⭐⭐

### Schema Validation Debugging
*Problem*: Early custom trace payloads failed ingestion with a 422 error.
*Lesson*: The backend Pydantic schema (`SpanInput`) is the absolute source of truth. Testing revealed that specific fields (`service_name`, `operation_name`, `duration_ms`, `status`) are strictly required. Missing fields instantly reject the payload. 

### High-Latency RCA Test
We tested the RCA engine using `trace-high-latency-001`. 
*Data*: Total trace duration was `320,000 ms`. A single database span took `315,000 ms`.
*Math*: $315,000 / 320,000 \approx 98.4\%$ latency share.
*Result*: The deterministic engine correctly flagged this as an incident based on latency dominance, calculated its severity as HIGH (exceeding the high total latency threshold rules), and perfectly isolated the root cause with its RCA scoring without requiring LLM inference.

---

## PART 20 — DESIGN DECISIONS & TRADE-OFFS ⭐⭐⭐

| Decision | Why | Trade-off | Alternative |
| :--- | :--- | :--- | :--- |
| **FastAPI** | Fast, async, built-in Pydantic validation. | Less "batteries-included" than Django. | Django, Flask. |
| **PostgreSQL** | Robust concurrency for multiple external clients writing telemetry. | Harder to set up locally than SQLite. | SQLite (used initially, caused write locks). |
| **Deterministic RCA** | Fast, cheap, and explainable scoring algorithm. | Requires manual tuning of threshold weights. | AI-only RCA (expensive, slow, hallucinates). |
| **Render `render.yaml`** | Infrastructure as code; guarantees deployment reproducibility. | Tied to Render's specific syntax/ecosystem. | Manual UI configuration or Docker/Kubernetes. |
| **No 3rd-party Dependency SDK** | Uses `urllib` to ensure clients have no version conflicts. | slightly more verbose connection code than `requests`. | using `requests` or `httpx` packages. |

---

## PART 21 — BUGS / PROBLEMS / FIXES ⭐⭐⭐

### Problem 1: Database Locks during E2E testing
* **Root Cause**: SQLite locks the database file when multiple processes try to write simultaneously.
* **How I Debugged**: Tests failed intermittently with `database is locked`.
* **Fix**: Migrated production to PostgreSQL which handles concurrent writes natively.

### Problem 2: Payload 422 Rejections
* **Root Cause**: Client payloads were sending `status: "failed"` instead of `status: "ERROR"`.
* **Fix**: Added an explicit `@field_validator` on the Pydantic model to enforce case-insensitive exact matching for `['OK', 'ERROR', 'UNSET']`.
* **Interview Lesson**: Always enforce strict data contracts at the API boundary.

### Problem 3: Render Database Expiration Outage
*(Detailed in Part 18)*. 
* **Fix**: Re-provisioned via Infrastructure as Code (`render.yaml`).
* **Interview Lesson**: Infrastructure should be declarative. Updating a YAML file safely orchestrated the creation of a DB and the secure passing of credentials to the backend.

### Problem 4: The Paste Trace "Ghost Trace" Bug
* **Root Cause**: The frontend template for Paste Trace generated a new unique `trace_id` but reused hardcoded `span_id`s. Because `span_id` is the primary key in the database, the backend's duplicate-span check silently skipped inserting the new spans. However, the AI summary was still generated synchronously from the in-memory payload, creating a "ghost trace": a TraceSummary row existed, but no actual spans existed for that trace in the database. This caused the Trace Details view to show 0 spans and 0 ms duration.
* **Fix**: Updated `PasteTrace.js` to dynamically generate unique `span_id`s while using a `spanIdMap` to preserve the `parent_id` relationships (Commit `f777a0a`). Additionally, hardened `TraceDetail.js` with defensive error handling so an API response like `{"error": "Trace not found"}` is not parsed as a valid trace.
* **Interview Lesson**: The primary root-cause fix was ensuring primary key uniqueness (`span_id`). Defensive frontend coding (TraceDetail) was secondary but necessary to handle edge cases gracefully.

---

## PART 22 — INTERVIEW QUESTIONS ⭐⭐⭐

### Beginner
*   **What is TraceStory?** An AI-powered distributed tracing platform that ingests JSON telemetry, finds bottlenecks, and generates plain-English diagnostic summaries.
*   **What is a trace vs a span?** A trace is the full request lifecycle. A span is a single operation inside that request (like a DB query).

### Backend / API
*   **Explain the ingestion endpoint.** `POST /api/ingest` receives a JSON array of spans. FastAPI routes it. Pydantic validates the schema. Duplicate `span_id`s are skipped. Spans are saved to PostgreSQL via SQLAlchemy. Finally, synchronous calls run RCA scoring and Groq LLM summarization before returning the HTTP 200 response.
*   **How does Pydantic validation work?** It acts as a strict typing boundary. If a payload sends a negative duration, Pydantic intercepts it before my code runs and returns a 422 error.

### Database
*   **Why PostgreSQL?** TraceStory is a central receiver for telemetry from multiple services. SQLite locked up during concurrent writes. PostgreSQL natively supports high concurrency.
*   **Explain your schema.** We have `spans` (raw data), `trace_summaries` (AI output), and `incidents` (RCA findings). They are logically joined by `trace_id`.
*   **Why is span_id unique?** `span_id` serves as the primary key because every execution operation across the entire platform must be uniquely identifiable. Reusing span IDs causes database insertion skips due to primary key collisions.
*   **How does parent-child span mapping work?** A trace is a tree structure. The root span has `parent_id = null`. Every child span stores the `span_id` of its caller in its `parent_id` field. We recursively walk this map in the frontend to build the Gantt chart and in the backend to identify leaf nodes for RCA.

### System Design / Architecture
*   **Explain TraceStory's HLD.** SDK -> FastAPI Ingestion -> Validation -> PostgreSQL -> RCA Engine -> Groq LLM -> React Dashboard.
*   **What happens with 1 million traces?** The current synchronous architecture would bottleneck. I would introduce a Kafka ingestion queue and background workers (Celery) to handle database writes and LLM calls asynchronously.

### AI / LLM
*   **Why not use an LLM for everything?** LLMs are slow, expensive, and hallucinate. I use a deterministic algorithm to actually *find* the root cause (fast, accurate), and only use the LLM to *explain* it.
*   **What happens if Groq fails?** My backend catches the timeout exception and falls back to a deterministic string generator, ensuring the system remains functional.

### Debugging
*   **What was your hardest debugging issue?** The "Ghost Trace" bug. When testing the Paste Trace feature, the AI summary worked, but the UI showed 0 spans. I realized the template reused hardcoded `span_id`s, causing the DB to silently ignore them while the LLM successfully generated a summary from the in-memory payload.
*   **How did you fix it?** I wrote a mapping function in React that generates unique `span_id`s on the fly while preserving the `parent_id` relationships before sending the payload.

### Scalability & Limitations
*   **What are the limitations of the current system?** Ingestion is synchronous, meaning the client waits for the database write and the Groq LLM API response. There is no authentication or rate limiting.
*   **What would you change for production scale? / If you had another month?** I would decouple ingestion from processing. `/api/ingest` would drop payloads onto a Kafka queue and return 200 immediately. Background workers (Celery) would consume the queue, save to the DB, and call the LLM asynchronously. I would also add JWT authentication and RBAC.

### DevOps
*   **How did you deploy?** Using Render. I defined my React frontend, Python backend, and PostgreSQL DB entirely in a `render.yaml` Blueprint for reproducible Infrastructure as Code.
*   **What happened when the database expired?** The backend crashed. I diagnosed the suspended DB in Render, updated `render.yaml` to provision a new free instance, and Render automatically re-wired the connection strings on deploy.
*   **Why TraceStory instead of existing observability platforms?** TraceStory demonstrates how to extend a standard observability pipeline with deterministic RCA and AI. It's an exploration of combining telemetry with LLMs to automatically write incident post-mortems, not a replacement for mature enterprise tools like Datadog.

---

## PART 23 — RAPID REVISION SHEET

### TraceStory — 5-Minute Interview Revision
*   **Problem**: Distributed microservice logs are unreadable and hard to debug.
*   **Solution**: Ingest traces, find bottlenecks deterministically, and explain them with AI.
*   **Architecture**: Python/FastAPI (Backend), React (Frontend), PostgreSQL (Database), Groq (AI).
*   **Data Flow**: SDK -> Pydantic Validation -> DB Save -> RCA Scoring -> LLM Summary -> React UI.
*   **Database**: PostgreSQL. Tables: `spans`, `trace_summaries`, `incidents`.
*   **Incident Detection**: Rule-based. Triggers on Errors, $\ge 70\%$ Latency Dominance, or $1.5\times$ historical category latency.
*   **RCA**: Scores spans by Error status (+100), latency share, and leaf node position.
*   **LLM**: Groq LLaMA only *explains* the deterministic findings. It does not calculate them.
*   **Deployment**: Render (Static Site + Web Service + Managed PostgreSQL) via `render.yaml`.
*   **Biggest challenge**: Differentiating between slow LLM generation and fast ingestion. Solved by separating core deterministic RCA from LLM generation.
*   **Security answer**: Pydantic validation, CORS `FRONTEND_ORIGIN`, and environment variables (`GROQ_API_KEY`).
*   **Scalability answer**: (Future) Add durable queue for asynchronous ingestion and ClickHouse for time-series storage. 

*(End of Documentation)*
