# TraceStory asynchronous processing

## Architecture

```mermaid
flowchart TD
    SDK[Applications / compatible Python SDK / React] --> API[FastAPI: validation and acceptance]
    API --> DB[(PostgreSQL: spans, requests, revisions, outbox)]
    DB --> Dispatcher[Separate outbox dispatcher and reconciler]
    Dispatcher --> Redis[Redis: Celery broker]
    Redis --> Ingest[Celery ingestion queue]
    Ingest --> RCA[Existing deterministic RCA and severity]
    RCA --> Fallback[Persist incident or healthy insight and usable fallbacks]
    Fallback --> DB
    DB --> Dispatcher
    Redis --> Enrich[Celery enrichment queue]
    Enrich --> Groq[Optional Groq summaries, explanations and classification]
    Groq --> DB
    DB --> Read[Read and processing status APIs]
    Read --> UI[Existing React dashboard with bounded polling]
```

PostgreSQL is authoritative. Redis carries tasks, and no Celery result backend is required.
Delivery is at least once. Database constraints, row locks, event completion checks, execution
leases, revision checks, and regeneration generations make repeated execution safe; this is
not an exactly-once system. Kafka and WebSockets are not included.

## Acceptance and transaction boundaries

`POST /api/v2/ingest` validates bounded input, canonicalizes duplicate spans, creates a request,
inserts genuinely new spans, advances affected trace revisions, records request-to-trace
revision associations, and inserts deterministic processing outbox events in **one transaction**.
It returns 202 only after commit. Persisting spans at acceptance deliberately closes the
span-identity race before returning; the worker loads these durable spans rather than storing
a second raw copy of the request. RCA and Groq do not execute in this HTTP path.

PostgreSQL `INSERT ... ON CONFLICT ... RETURNING` handles atomic insertion. Sorted per-trace
row locks serialize concurrent overlapping requests. Global span IDs are retained. Matching
span content is ignored; changed content under the same ID returns 409. Pre-upgrade spans
without hashes are compared against their stored fields when first encountered.

`Idempotency-Key` is optional and globally unique when supplied. The payload hash covers
normalized unique spans in stable order plus explicit completion signals. Equivalent span
ordering and identical duplicates do not create new work. A reused key with different
normalized content returns 409. Retrying a key returns the original request ID and its current
status. Clients should retain their key across ambiguous network failures.

Each request can contain multiple traces. `ingestion_traces.target_revision` tracks the revision
needed by each request even when later requests advance the same trace. A request completes
when deterministic processing has covered all its target revisions; optional AI enrichment
may continue afterward.

## Trace assembly and revisions

`completed_trace_ids` explicitly closes the listed traces. The React paste form sends these
signals because its pasted batch represents a submitted snapshot. Streaming SDK clients can
omit them and use the configurable inactivity policy. A root span is never treated as an
implicit completion signal. Missing parents are allowed; known cross-trace parents and cycles
are rejected. An inactivity-completed trace may still have missing external parents.

Without an explicit signal, analysis becomes due at the earlier of:

* Last genuinely new span plus `TRACE_ASSEMBLY_IDLE_SECONDS` (default 5).
* Assembly start plus `TRACE_ASSEMBLY_MAX_SECONDS` (default 60).

The worker leaves an assembling trace partial and reschedules its durable event until due.
A new span advances `data_revision`; identical duplicates do not. Late spans reopen assembly,
invalidate the current result's completeness, and schedule another analysis. The worker
persists `analysis_revision` with its deterministic results. Old tasks cannot commit over a
new revision. Regeneration uses a separate generation counter so older requests for the same
data revision also cannot overwrite a newer regeneration.

The original detection functions, scoring weights, severity thresholds, and summed span
duration are retained. Summed span duration is not wall-clock elapsed trace time.

## Worker transactions

Both workers first lock their event and trace, check semantic completion and due time, and
commit a durable execution-start counter and lease before expensive work. A duplicate delivery
during backoff is acknowledged without running providers. The ingestion worker then locks its
event and trace, reads stored spans, runs existing deterministic
analysis, and commits the following together:

* Refreshed incident metadata or a persisted healthy-trace performance insight.
* A usable summary fallback and incident explanation fallback.
* Completed deterministic stage state and its revision.
* Optional Groq enrichment intent in the outbox.
* Completion of the ingestion event and applicable ingestion requests.

There is no Groq call in this worker. The database transaction rolls back on failure.

The enrichment worker claims an expiring execution lease, takes a serializable snapshot, and
commits before provider I/O. It bounds provider prompts and omits raw attributes. It then
locks the event and trace again, verifies the claim, revision, and generation, and conditionally
stores successful results. Successful provider outputs are reused on retries for unchanged
revisions. Missing credentials never create a fake-key request.

Category classification remains available. Legacy endpoints retain synchronous classification
behavior. In v2, deterministic categories and explicit categories govern the RCA baseline;
Groq category recommendations are stored separately instead of silently moving that baseline.

## States and usable output

The processing API returns independent ingestion, RCA, summary, explanation, and enrichment
states. A healthy trace reaches completed RCA with `analysis_outcome=healthy`. A fallback
counts as completed usable output with `summary_source` / `explanation_source = fallback`.
AI success updates the applicable source to `groq`.

Because deterministic results and fallbacks commit atomically, a fast trace can move directly
from Accepted to Explanation Completed in a poll. RCA Completed remains an explicit stage.
`enrichment_state=RETRYING` or `FAILED` never erases usable deterministic/fallback output.
Requests complete at deterministic processing; the frontend continues polling individual
trace enrichment until terminal, or until its bounded polling budget is exhausted.

## Outbox recovery

The dispatcher atomically claims due events using a random claim token and expiring lease,
publishes event IDs to Celery, and marks delivery only after publication returns. Broker
publication retries are disabled inside Celery so the outbox owns retry accounting. Failure
details are sanitized exception class names, not credential-bearing connection strings.

The consumer can execute before the dispatcher records delivery; conditional delivery updates
cannot regress a completed or rescheduled event. A publish-success / database-update crash
can publish twice, which is safe. Execution completion lives in PostgreSQL.

The same dispatcher process periodically reconciles expired claims and delivered events
without completion. Active execution leases are respected. Publication failures are fenced
by the original claim token. Publication and queue waiting retry indefinitely with bounded
backoff, without consuming execution budget. `attempts` counts publication claims,
`delivery_recoveries` counts abandoned publication/queue recovery, `execution_starts` is committed
before processing, and `execution_failures` records failures or expired actual execution leases.
Repeated child crashes exhaust the durable execution budget and become FAILED. Sibling events
already covered by successful analysis are completed without changing trace state. A fallback remains usable
if only enrichment fails. Redis loss can trigger recovery from uncompleted delivered events.

After correcting a terminal failure, an operator can explicitly retry it:

```sh
python -m backend.workers.reconciliation --retry-event EVENT_ID
```

This refuses obsolete revisions and regeneration generations. It changes database work state;
run it only against the intended environment. Plain `python -m backend.workers.reconciliation`
runs one recovery pass. The dispatcher runs recovery continuously, so Celery Beat is unnecessary.

## Optional caching

Only saved, complete, current-revision summaries are cache candidates. Keys include trace ID,
revision, source, and result update timestamp. TTL is bounded to 1–300 seconds. Missing Redis,
connection failures, and invalid cached data fall back to PostgreSQL. Old keys expire naturally.

`CACHE_REDIS_URL` is separate and disabled by default; it never inherits the broker URL.
Use an independently configured cache service if enabling eviction. Do not give the broker an
evicting memory policy. PostgreSQL remains the status source even when caching is enabled.

## Operational limits

The defaults bound one request to 1000 spans, 2 MB of wire input, and 16 KB of attributes per
span. A trace can accumulate multiple batches. Large accumulated traces are still loaded into
worker memory for the existing algorithm; load-test memory and processing duration before
raising limits. HTTP acceptance still depends on PostgreSQL availability.

Durations are finite and bounded individually and cumulatively before acceptance writes.
Invalid pre-upgrade values are flagged/sanitized on relevant reads and rejected for analysis;
there is no automatic repair of historical data. Category rules run on the complete stored
trace, with explicit overrides retained. Parent validation checks existing children when a
missing parent arrives, with sorted PostgreSQL advisory locks to serialize conflicting edges.

API keys and PostgreSQL-backed shared request/concurrency limits protect every /api route.
There is one shared workspace, with no tenant isolation or per-user roles. `/ready` gates on
SQL/schema/access configuration, independently of the Redis broker. See deployment.md for
credential rotation and controlled release instructions.

Incident lists preserve historical evidence with analysis_revision, current_revision, stale
and evidence_status fields; they do not label old severity as current during reanalysis. The
frontend displays this evidence and bounds polling by request and wall-clock deadlines. Later
revision hints restart a previously terminal query. Outbox and request history are not pruned
automatically; plan retention, archival and edge limits before sustained production traffic.
No production deployment is performed here.
