# Reliability hardening report

Branch: `feature/async-processing-architecture`. Date: 12 December 2026.

**Verdict: Ready for controlled staging validation in a single trusted workspace. Not certified
for production.** Mandatory code blockers A–F are implemented and tested locally, including
real PostgreSQL, Redis, Linux prefork workers and production-image smoke checks. Hosted Render,
live Groq, representative load, operational alerts and backup restoration remain unverified.
No push, hosted deployment, production database access or production migration was performed.
Private `.env` and the pre-existing root files `openapi.json`, `test.py`, `test_trace.py`,
`test_trace2.py` were not modified or staged.

Changes are organized into local commits: `2c15f35` (backend, migration, SDK and isolated
distributed tests), `6e4a3c1` (authenticated React lifecycle/evidence), and a final deployment
configuration/documentation commit. Nothing was pushed or merged.

## Findings and exact implementation locations

| Finding | File / function | Change and evidence |
|---|---|---|
| 1: completed RCA regressed by obsolete sibling | `backend/workers/ownership.py:satisfied, finish`; `reconciliation.py:record_failure, reconcile` | Stage completion/revision/generation is checked before failure. Covered siblings become completed without modifying successful RCA. Regression runs on SQLite and PostgreSQL. |
| 2: queue backlog exhausted execution retries | `reconciliation.py:reconcile`; `dispatcher.py:dispatch_once` | Publication claims, delivery recoveries, durable execution starts and actual failures have separate counters. Queue age recovery never consumes execution budget. Eight actual Redis publications without workers recover successfully. |
| 3: expired publisher changed newer ownership | `dispatcher.py:dispatch_once` | Every failure update requires its original claim token, CLAIMED status, no completion and no execution token. Success is fenced as well. Tested with real Redis publication and a delayed obsolete publisher failure after a newer dispatch. |
| 4: duplicate deliveries bypassed backoff | `ownership.py:acquire` | Due time checked under event/trace locks before durable start/provider work. Four real Redis explanation messages are deferred, spend zero execution starts, and later complete when due. |
| 5: unbounded poison-task crashes | `ownership.py:acquire`; `ingestion_tasks.py:process_ingestion`; `explanation_tasks.py:process_explanation`; `reconciliation.py:record_failure` | Execution start/token/lease commits before work. Repeated expired actual executions exhaust SQL budget, independently of Celery's retry counter. Three real prefork child exits terminate the poison event; replacement workers process subsequent healthy work. |
| 6: finite values overflowed totals | `schemas/ingestion.py:SpanInput`; `services/numeric.py:validated_total, json_safe`; `ingestion.py:accept`; `processing.py:analyze` | Default maximum 24 hours/span and 86,400,000,000 ms/trace. Finite aggregate checked before insert. Rejected requests roll back atomically. Extreme finite, infinity, NaN, aggregate-limit and arithmetic-overflow regressions retained. Relevant legacy reads validate/sanitize invalid stored numbers; no historical data is silently rewritten. |
| 7: unfenced legacy regeneration | `services/regeneration.py:schedule_regeneration`; `routers/summary.py:regenerate_summary, get_summary`; `explanation_tasks.py:execute_explanation` | Atomic legacy adoption, revision-aware outbox scheduling and generation/token checks before result commit. Missing legacy-summary reads no longer create an independent writer. Real local Groq HTTP emulator blocks the old response while a V2 request advances revision; old summary cannot replace newer analysis. |
| 8: anonymous data access / workload exposure | `backend/security.py:authenticate, AuthenticationMiddleware, protected`; `main.py` router dependencies | All /api routes authenticate before body parsing; constant-time digest comparison, rotation, fail-closed configuration. SQL shared rate/concurrency admission with expiring leases. Tests cover protected routes, actual overlapping requests using distinct DB sessions, rotation, limits and recovery. |
| 9: stale severity presented as current | `services/incidents.py:incident_view`; `routers/traces.py:get_all_traces`; `routers/incidents.py:get_all_incidents, get_incident_detail`; `IncidentEvidence.js`, `AllTraces.js`, `IncidentsList.js`, `TraceDetail.js` | Incident revision stored alongside evidence. Lists retain and label historical severity while exposing current processing/failure state; current trace severity is cleared during reanalysis. Regression checks API evidence and rendered historical labels. |
| 14: live but unmigrated service marked healthy | `backend/readiness.py:check_ready`; `main.py:ready`; `render.yaml`; `compose.yaml` | /health remains liveness; /ready checks SQL, Alembic head, required tables/columns and credentials. No Redis dependency. Missing-schema and dead-broker tests pass. Real broker-down smoke still accepts ingestion and returns readiness 200. |
| 16: distributed tests provided false confidence | `tests/integration/conftest.py`, `worker_app.py`, `test_distributed_recovery.py`; `compose.test.yaml`; `Dockerfile.test` | Five real PostgreSQL/Redis/Linux-worker tests supplement retained unit/in-memory tests. OS child death is real; SQL timestamps advance lease/backlog clocks to avoid minutes of test waiting. Provider race uses the actual Groq SDK against local HTTP, not a live external account. |
| Category depends on batch boundaries | `services/processing.py:analyze`; `services/ingestion.py:accept` | Recompute deterministic category from the entire persisted trace; retain and validate explicit override separately. Split-versus-whole batch regression passes. Groq recommendation stays advisory for V2. Legacy successful classification remains a stored override. |
| Late parent introduces cross-trace edge | `services/trace_assembly.py:validate_relationships`; `services/ingestion.py:accept` | Validate inbound existing children as well as outgoing ancestors. Sorted PostgreSQL advisory locks serialize new IDs and referenced parents before sorted trace locks. Partial traces with genuinely absent parents remain supported. |
| Polling hangs / fails to restart | `hooks/useProcessingStatus.js`; `App.js:fetchTraces` and refresh effect | Abortable per-request deadline, finite polls/wall-clock budget, stale-response guards, independent refresh retries, manual resume and revision/generation hints. Tests include never-resolving promises, failed refresh, later revision, unmount and selection changes. |
| SDK timeout mismatched HTTP work | `tracestory_sdk/client.py:TraceStory.__init__, _request`; `routers/ingest.py:legacy_ingest` | Default socket timeout 30 seconds; optional api_key argument/environment Bearer. Legacy HTTP finishes deterministic analysis/fallback and leaves optional enrichment durable. No hidden automatic retries; async submission preferred for large batches. urllib is not a strict wall-clock timeout or universal server SLA. |
| Historical request refresh locking | `services/processing.py:refresh_requests` | Refresh only unresolved linked requests, acquire sorted request locks once for a multi-trace acceptance transaction, and reload current states after lock acquisition. Completed request history remains immutable. |
| Legacy schema adoption lacked preflight | `migrations/versions/0001_existing_schema.py:upgrade` | Check required columns and primary keys before creating/adopting legacy tables. Fresh/adoption/rollback tests run on PostgreSQL and SQLite. Already-versioned databases do not rerun this baseline migration. |

The four deterministic functions `detect_incident`, `calculate_rca`, `calculate_severity`,
and `generate_performance_insight` have identical Python ASTs to `main`. Their weights,
thresholds and summed-duration arithmetic were not changed. No existing tests were removed
or their assertions relaxed. Five initial hardening regressions were observed failing before
the fixes and are retained.

## Database changes

Additive migration `0003_reliability_hardening.py` follows `0002`:

* Outbox: execution_starts, execution_failures, delivery_recoveries, last_started_at, checkpoint.
  Existing execution_attempts remains a compatibility alias for recorded execution failures.
* Incident: analysis_revision, backfilled from known trace analysis revision (zero for untracked).
* Trace processing: enrichment_revision, enrichment_completed_generation, category_override.
* Shared admission: access_budgets and request_leases with lookup/expiry indexes.
* Additional spans.parent_id and ingestion_requests.status indexes.

No legacy span, summary or incident table is dropped during upgrade. Downgrade to 0002 removes
only these additions, retaining core data and outbox rows but losing new accounting,
checkpoints and access-budget data. Stop all processes and back up first; current code requires
the head schema. Full head → 0001 → head migration tests preserve existing span rows, and
unversioned legacy adoption preserves summaries. Baseline preflight is intentionally limited
to required columns and primary keys, not every possible custom type/constraint drift.

## Verification actually executed

| Run | Actual result | Infrastructure |
|---|---|---|
| Full backend/SDK/API/regression/migration suite | **201 passed, 5 skipped, 0 failed** | Native Windows Python; SQLite plus real PostgreSQL 17 random test schemas at loopback port 55441. Five Linux distributed tests deliberately skipped here. |
| Distributed suite via Compose integration profile | **5 passed, 0 failed** | Linux Python 3.13, actual Redis 7 DB 15 and PostgreSQL 17, real Celery prefork subprocesses. Separately executed, not inferred from the skipped Windows tests. |
| Frontend Jest | **18 passed, 6 suites, 0 failed** | React Testing Library, mocked network and fake clocks where applicable. |
| Frontend production build | Successful | Existing pinned dependency tree; no dependency refresh to suppress warnings. |
| Original RCA algorithm check | 4/4 function ASTs identical to main | Static comparison using Python AST. |
| Production Dockerfile/Compose smoke | Passed | Fresh named local project, one-shot migration, separate API/worker/dispatcher, SQL and Redis. /ready 200, anonymous data access 401, authenticated V2 202, RCA/fallback/enrichment completed and incident read 200. |
| Broker outage/restart smoke | Passed | Stopped only smoke project's Redis. /ready remained 200; ingestion returned 202 and SQL status remained queryable. Restarting Redis completed previously accepted work. |

The full backend run has one Starlette/httpx deprecation warning. The frontend build reports
an old Browserslist dataset and Node fs.F_OK deprecation; it still compiles successfully.
An initial distributed run failed because the test producer inherited memory:// while workers
used Redis; the harness now sets the environment and app broker consistently. Assertions were
not weakened. Final distributed results above use real Redis for producer and consumer.

Distributed tests cover backlog/recovery, bounded poison crashes, expired publisher failure,
backoff duplicates and revision races. Unit tests still simulate Groq rate limits, timeouts,
permanent errors and cache failures. The local HTTP Groq emulator verifies SDK/worker plumbing
and fencing, not the live model or external provider reliability. Tests have not simulated a
host reboot, PostgreSQL failover, disk exhaustion, all network partitions, or every crash point.
The three-crash test accelerates SQL lease expiry after observing actual child exit code 73;
it does not wait the default 180 seconds for each lease.

## Setup and controlled release

See [deployment.md](deployment.md) for complete commands and environment defaults,
[integration.md](integration.md) for HTTP contracts, [sdk.md](sdk.md) for client configuration,
and [async-architecture.md](async-architecture.md) for the architecture diagram/workflow.

Local Compose requires a privately generated TRACESTORY_LOCAL_API_KEY in the shell and
`docker compose --env-file .env.example up --build`. Enter the same key in the dashboard.
Never store it in source, frontend build variables or public configuration. Native development
may explicitly use loopback-only TRACESTORY_LOCAL_MODE=1. Hosted services must use keys and TLS.

Rotation accepts old/new comma-separated TRACESTORY_API_KEYS temporarily, then removes the old
key after clients switch. Rate and concurrency budgets share PostgreSQL across all API processes
and keys; quotas do not depend on Redis. Concurrency uses a crash-expiring lease, so requests
must be bounded below AUTH_LEASE_SECONDS by appropriate upstream/request timeouts.

Render Git service auto-deployment is disabled in the Blueprint and API health uses /ready.
This configuration was checked against public Render documentation, not applied to an account.
Release order: approved backup/target verification → stop old writers/workers → reviewed migration
once → configure credentials/origins/broker → start API/worker/dispatcher → verify readiness and
synthetic processing → activate traffic. Do not run a migration in every process startup.

## Modified/new file inventory

Modified backend files: config.py, main.py, models.py; messaging/dispatcher.py and outbox.py;
routers/ingest.py, traces.py, summary.py, incidents.py; schemas/ingestion.py;
services/ingestion.py, processing.py, trace_assembly.py; workers/ingestion_tasks.py,
explanation_tasks.py and reconciliation.py.

New backend files: security.py, readiness.py; services/numeric.py, incidents.py, regeneration.py;
workers/ownership.py. New migration: migrations/versions/0003_reliability_hardening.py.
Modified baseline migration: migrations/versions/0001_existing_schema.py (legacy preflight).

Modified frontend files: src/App.js, App.test.js, api/client.js; components/AllTraces.js,
CompareView.js, IncidentsList.js, PasteTrace.js, TraceDetail.js; hooks/useProcessingStatus.js
and useProcessingStatus.test.js. New: api/client.test.js; components/ApiAccess.js,
IncidentEvidence.js and IncidentsList.test.js.

Modified tests: tests/conftest.py, test_migrations.py, test_sdk_async.py.
New tests: test_hardening.py, test_hardening_views.py, test_access_readiness.py;
integration/__init__.py, conftest.py, worker_app.py, test_distributed_recovery.py.
SDK: tracestory_sdk/client.py. Deployment: .env.example, render.yaml, compose.yaml,
new compose.test.yaml and Dockerfile.test. Docs: README.md, async-architecture.md,
deployment.md, integration.md, sdk.md, implementation-report.md (historical notice),
new hardening-plan.md and this report. No dependency-version changes were necessary.
Task-owned smoke overrides/build/test artifacts live under ignored .test-artifacts/.

## Remaining limitations and gates before production

* One trusted workspace: no tenant isolation, RBAC, user identity or audit log. API keys grant
  all protected capabilities. Public multi-user hosting requires a separate security design.
* Production rollout is not executed. Validate Render settings, TLS/origins, real credentials,
  migration against a sanitized representative copy, backup restoration and live Groq in staging.
* Establish workload limits with representative traces, database connection budgets and task
  timeouts. Accumulated traces still load into memory; list APIs perform legacy per-trace queries.
  Shared admission is not protection against all resource-exhaustion or slow-client attacks.
* Monitor and alert on oldest pending work, failed executions, throughput, pool pressure and
  disk usage. /ready excludes Redis/workers intentionally and checks schema version/columns,
  not every possible schema drift. Retention/archival automation is not implemented.
* Broker outage can create harmless duplicate queued messages on periodic recovery; backlog
  never ages into terminal failure. Prolonged outages require operational capacity management.
  Exactly-once delivery/external provider billing is not promised.
* Legacy synchronous classification/comparison still use bounded optional provider requests;
  large multi-trace legacy requests can exceed a client socket timeout. Prefer V2 and retained
  idempotency keys for transport retries. urllib does not enforce a total wall-clock deadline.
* Historical incidents are retained while reanalysis is pending/failed. The existing one-row
  per-trace model still replaces/deletes evidence after successful newer analysis; full immutable
  incident history is not implemented. Invalid legacy numeric data needs explicit correction.

No mandatory confirmed code finding is knowingly left unresolved. Remaining items above are
explicit production validation/operational gates or scope limitations, not claims of tested
production reliability.
