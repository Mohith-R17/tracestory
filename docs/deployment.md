# TraceStory deployment and local operation

The backend now requires explicit Alembic migrations and separate API, Celery, and outbox
processes. See [the architecture](async-architecture.md) for transaction and recovery behavior.

## Local Docker Compose

From the repository root, generate a key privately and export it for Compose. Do not put
actual keys into committed files or frontend build variables:

```sh
export TRACESTORY_LOCAL_API_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose --env-file .env.example up --build
```

This starts dedicated local PostgreSQL and Redis volumes, runs migrations in a one-shot
container, then starts the API, worker, dispatcher, and existing React frontend. Open
http://localhost:3000 and http://localhost:8000/docs. The database credentials in Compose are
public local-development-only values; do not reuse them for hosted databases. PostgreSQL and
Redis are not published on host ports. The API and frontend bind to loopback on the host.
Enter the key in the dashboard API access form. It stays in tab memory and clears on reload.
PowerShell key generation: `$env:TRACESTORY_LOCAL_API_KEY = .venv/Scripts/python.exe -c "import secrets; print(secrets.token_urlsafe(32))"`.
Readiness fails closed until credentials are configured; the loopback bypass does not apply
to container traffic.

Groq is optional. To enable it, set `TRACESTORY_LOCAL_GROQ_API_KEY` in the shell used by Compose;
otherwise all fallbacks work without an external call. Compose does not load the application's
`.env` as container application configuration, and no production DATABASE_URL is interpolated.
`docker compose down` preserves data volumes. Do not add `--volumes` unless intentionally
removing this isolated development data. Docker/Redis container execution needs a running
Docker daemon; configuration alone does not verify that deployment.

## Native development

Use Python 3.13+ and Node 22+. Install dependencies in a virtual environment:

```sh
python -m pip install -r requirements-dev.txt
cd frontend
npm ci
```

Configure a **dedicated development database**, not a production connection. Supply
DATABASE_URL and a Redis broker URL in the shell or your existing private .env. Never commit
.env. Alembic requires a separate explicit `MIGRATION_DATABASE_URL`; it deliberately does not
infer the target from .env. For an isolated local SQLite development database, PowerShell is:

```powershell
$env:DATABASE_URL = 'sqlite:///./tracestory-local.db'
$env:MIGRATION_DATABASE_URL = $env:DATABASE_URL
.venv/Scripts/python.exe -m alembic upgrade head
```

For PostgreSQL, set both URLs to the verified dedicated development database instead. For native
loopback development, explicitly set `TRACESTORY_LOCAL_MODE=1` with no configured API keys,
or set `TRACESTORY_API_KEYS` and leave local mode disabled. Never enable the bypass on hosting. Start
Redis with persistence and noeviction. Run these commands in **separate terminals** from the
repository root:

```sh
uvicorn backend.main:app --host 127.0.0.1 --port 8000
celery -A backend.workers.celery_app:celery_app worker -Q ingestion,enrichment --loglevel=info --concurrency=2
python -m backend.messaging.dispatcher
```

In frontend/, run `npm start`. Native Windows Celery development should use `--pool=solo`
without prefork concurrency; Linux/Compose is the supported deployment target for prefork
worker-loss handling and hard time limits. The updated start.sh can launch these separate processes on Linux after dependencies,
Redis, and explicit development migrations are ready. It stops only its own children.

## Migration safety and existing data

* `0001` creates the three legacy tables only when absent; otherwise it adopts them.
* `0002` adds nullable spans.payload_hash and creates ingestion_requests, trace_processing,
  ingestion_traces, and outbox_events. Existing span/summary/incident rows are preserved.
* `0003` adds durable execution counters/checkpoints, enrichment revision checkpoints, category
  overrides, incident analysis revision, admission tables and lookup indexes. Downgrade removes
  these additions while retaining core tables and outbox records, losing the new accounting
  and authorization metadata. Stop every process before downgrade; prefer forward fixes and
  backup first. New code refuses readiness on the older schema.
* Legacy adoption in `0001` validates required columns and primary keys before changing anything.
  Already-versioned databases do not rerun this check. It is not a complete schema-drift repair
  tool; inspect custom legacy schemas before migration.
* Application imports no longer run create_all. A fresh database needs `alembic upgrade head`.
* Test migrations use disposable SQLite databases and, when explicitly configured, guarded
  PostgreSQL test schemas. They never read the application database URL as a migration target.
* Before a hosted migration: verify the URL privately, back up data, review the migration,
  pause old/new writers for the additive rollout, migrate once, then start the API/workers.
* Downgrading to 0001 removes new operational tables/hash metadata while retaining legacy
  tables. It loses new work history and must not run with workers active. Baseline downgrade
  intentionally never deletes legacy tables. No production migration is authorized by merely
  reading these instructions.

## Render

`render.yaml` retains the existing frontend/backend/database identities and declares two
separate background workers (Celery and dispatcher), plus a persistent Key Value broker with
noeviction. The API web service does not run workers. Current Render guidance supports this
layout: [Celery deployment](https://render.com/docs/deploy-celery),
[Blueprint reference](https://render.com/docs/blueprint-spec).

The API Blueprint uses `/ready` for health and requires privately configured `TRACESTORY_API_KEYS`.
Keys grant access to one shared workspace; tenant isolation and per-user roles are not implemented.
Git-based services set `autoDeployTrigger: 'off'` for a controlled migration-before-activation
release ([Render Blueprint reference](https://render.com/docs/blueprint-spec)). Creating or
applying a Blueprint still requires explicit release approval; this setting does not prevent
an operator from triggering a manual deployment.

The Blueprint does not automatically migrate a hosted database. Apply reviewed migrations once
through a controlled release step with explicit MIGRATION_DATABASE_URL **after approval**, before
starting new code. A paid-service pre-deploy command can be configured later for an approved
release policy. Do not run migrations independently in every worker's startup command.

Set GROQ_API_KEY privately on the API and worker, or omit it for fallbacks. `sync: false`
variables on an existing Blueprint must be supplied manually; keep secrets out of YAML. Align
service regions and configure FRONTEND_ORIGIN / REACT_APP_API_URL for the actual URLs.
Plans incur hosting costs; validate the Blueprint and selected plans in your account before
applying it. No push, hosted migration, or deployment is performed by this implementation.

## Configuration

| Variable | Default / purpose |
|---|---|
| DATABASE_URL | Required application database; PostgreSQL URLs normalized to psycopg |
| MIGRATION_DATABASE_URL | Explicit migration target; no implicit .env fallback |
| GROQ_API_KEY | Optional; absence immediately uses fallbacks |
| TRACESTORY_API_KEYS | Comma-separated keys, each at least 32 bytes; required outside explicit local mode |
| TRACESTORY_API_KEY | Singular server fallback; SDK reads this variable |
| TRACESTORY_LOCAL_MODE | 0; explicit native loopback bypass only when no keys are configured |
| AUTH_RATE_LIMIT_PER_MINUTE | 600, shared workspace fixed 60-second window in PostgreSQL |
| AUTH_MAX_CONCURRENT_REQUESTS | 20, shared across API processes and rotated keys |
| AUTH_LEASE_SECONDS | 180, crash recovery lease; must exceed request execution budgets |
| GROQ_MODEL | groq/compound-mini |
| GROQ_TIMEOUT_SECONDS | 5; provider retries are controlled through durable work |
| FRONTEND_ORIGIN | http://localhost:3000; comma-separated CORS origins |
| REACT_APP_API_URL | Frontend build-time API base ending in /api |
| REDIS_URL | Broker fallback if CELERY_BROKER_URL is unset |
| CELERY_BROKER_URL | redis://localhost:6379/0 if neither broker variable is set |
| CELERY_RESULT_BACKEND | Optional; disabled by default, not authoritative |
| CACHE_REDIS_URL | Optional separate disposable cache; disabled by default |
| CACHE_TTL_SECONDS | 30, capped at 300 |
| MAX_BATCH_SPANS | 1000 |
| MAX_PAYLOAD_BYTES | 2000000 |
| MAX_ATTRIBUTE_BYTES | 16000 |
| MAX_SPAN_DURATION_MS | 86400000 (24 hours), finite and nonnegative |
| MAX_TRACE_DURATION_MS | 86400000000, finite summed span duration |
| TRACE_ASSEMBLY_IDLE_SECONDS | 5; zero allowed for isolated tests |
| TRACE_ASSEMBLY_MAX_SECONDS | 60 |
| PROCESSING_MAX_ATTEMPTS | 5 durable execution starts/failures; queue waiting never consumes this budget |
| RETRY_MAX_SECONDS | 300, plus at most one second of jitter |
| OUTBOX_LEASE_SECONDS | 180, clamped above task time limit |
| OUTBOX_POLL_SECONDS | 2 |
| TASK_TIME_LIMIT | 120; soft limit is ten seconds lower |
| REDIS_VISIBILITY_TIMEOUT | 600, clamped above task time limit |
| PROMPT_MAX_CHARS | 12000; raw span attributes omitted from provider input |
| DB_POOL_SIZE / DB_MAX_OVERFLOW | 5 / 5 per process; budget across all workers |

Celery uses JSON only, late acknowledgement, worker-loss rejection, prefetch=1, and separate
ingestion/enrichment queues. The result backend is optional. Ensure worker concurrency,
database pool limits, lease duration, and Redis visibility timeout fit the actual workload.
The dispatcher reconciles broker loss and abandoned execution; durable retry state is in SQL.

`/health` remains the compatibility liveness endpoint. `/ready` checks SQL connectivity,
Alembic head, required tables/columns and access configuration. Redis is deliberately excluded
so broker outage does not prevent durable acceptance. This does not inspect every possible
constraint/type/index drift or prove worker health. Monitor dispatcher/worker processes,
oldest pending outbox age, FAILED records, processing delay, and database availability
separately; a successful liveness response alone does not establish worker health.

## Verification

```sh
python -m pytest -q -p no:cacheprovider
cd frontend
npm test -- --watchAll=false --runInBand
npm run build
```

Tests force an isolated database before application imports and disable real Groq calls.
For real PostgreSQL coverage, explicitly set TEST_POSTGRES_URL to a disposable database whose
name starts with tracestory_test_, hosted on 127.0.0.1 at a port >=55000. Fixtures create and
remove only randomly named schemas in that database. Production/remote URLs are refused.
The original in-memory worker test is retained. Additional tests use real PostgreSQL, Redis,
and Linux prefork workers, including actual child-process death and SQL lease recovery:

```sh
docker compose --env-file .env.example -p tracestory-hardening -f compose.test.yaml --profile integration run --build --rm integration
docker compose --env-file .env.example -p tracestory-hardening -f compose.test.yaml down
```

These services use dedicated ports 55441/56381, a test-only database, Redis DB 15 and tmpfs
PostgreSQL storage. Guards reject application/remote targets. Tests remove only their random
schemas and clear only the disposable Redis database. Never redirect them at an existing broker.
The process-kill injector is under tests and is not copied into the production image.

## Access operation and release sequence

Send `Authorization: Bearer <key>` or `X-API-Key: <key>` on every `/api` request, including
reads, legacy ingestion, comparison and regeneration. Missing/invalid credentials return 401;
missing/invalid server configuration returns 503; admission exhaustion returns 429 with
Retry-After. Use TLS and restrict edge traffic; CORS is not an authentication boundary.

Rotate by adding a new privately generated key alongside the old one, restarting API processes
consistently, distributing the new key, then removing the old one and restarting again. SDK
clients read their singular environment key at construction, so recreate them after rotation.
The browser never embeds credentials in a build or stores them in localStorage. Do not log
request headers at proxies. Keys grant workspace-wide access. Admission is lease-based: a
request running beyond its lease can overlap newly admitted work. Configure upstream/request
timeouts below AUTH_LEASE_SECONDS. These limits are not Internet-scale denial-of-service protection.

Before hosted activation: verify target and backup; stop old writers and workers; apply reviewed
migrations once; configure keys, origins, TLS and broker; start new API, worker and dispatcher;
require `/ready`; submit an authenticated synthetic trace and verify revision, fallback/incident
and outbox completion; check broker outage/recovery; then enable traffic. Monitor outbox age
and execution failures. Render and live Groq behavior still need staging verification. Local
tests do not certify production.


To reproduce PostgreSQL integration tests with installed PostgreSQL command-line tools on
Linux, create a fresh dedicated cluster directory (never reuse application data):

```sh
mkdir -p .test-artifacts
initdb -D .test-artifacts/postgres-tests -U tracestory_test -A trust --no-locale
pg_ctl -D .test-artifacts/postgres-tests -l .test-artifacts/postgres-tests/server.log -o "-h 127.0.0.1 -p 55439" start
createdb -h 127.0.0.1 -p 55439 -U tracestory_test --maintenance-db=postgres tracestory_test_async
export TEST_POSTGRES_URL=postgresql+psycopg://tracestory_test@127.0.0.1:55439/tracestory_test_async
python -m pytest -q -p no:cacheprovider
pg_ctl -D .test-artifacts/postgres-tests -m fast stop
```

This test-only cluster uses trust authentication on loopback, creates no application database,
and is distinct from DATABASE_URL and MIGRATION_DATABASE_URL. initdb refuses a nonempty data
directory. Native Windows uses the corresponding PostgreSQL .exe tools and PowerShell
`$env:TEST_POSTGRES_URL = '...'`; the same guarded database/port rules apply.
