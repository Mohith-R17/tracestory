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

The root [render.yaml](../render.yaml) defines **new, isolated, paid staging resources** for
`Mohith-R17/tracestory`, branch `feature/async-processing-architecture`. It does not use the
previous production-style resource names or local database credentials. Git deployments are
disabled with `autoDeployTrigger: 'off'`; **initial Blueprint creation still provisions and
deploys resources**, and later manual deploys still work. Review costs before applying it.

| Resource | Render type / plan | Responsibility | Estimated monthly base |
|---|---|---|---|
| tracestory-staging-frontend | Static Site | CRA build from frontend/, globally served static assets | $0 |
| tracestory-staging-api | Web Service / 0.5c-512mb | FastAPI, authenticated ingestion/status, `/ready` | $7 |
| tracestory-staging-worker | Background Worker / 0.5c-512mb | Celery ingestion + enrichment queues; one prefork child | $7 |
| tracestory-staging-dispatcher | Background Worker / 0.5c-512mb | Durable outbox publication and reconciliation loop | $7 |
| tracestory-staging-db | PostgreSQL 17 / 0.1c-256mb | Authoritative data, processing state and outbox; 1 GB disk | $6 + $0.30 storage |
| tracestory-staging-broker | Key Value / 256mb | Celery broker; noeviction, journal-snapshot persistence | $10 |

**Estimate: $37.30/month**, assuming one instance of each process, continuous operation,
1 GB PostgreSQL storage and current list prices as checked on 2026-12-12. Excludes workspace
fees, bandwidth/build overages, tax, Groq and any one-off compute. Check the actual order
summary: [Render pricing](https://render.com/pricing) and
[compute plan IDs](https://render.com/docs/compute-plans). This is a low-traffic staging
budget, not a production capacity estimate. PostgreSQL has only 256 MB RAM / 0.1 CPU; monitor
memory, latency, disk and connection usage and increase its plan before load testing. Disk
autoscaling is explicitly disabled for cost control; storage can be increased but not shrunk.

All server processes and datastores use Oregon. Both datastores have `ipAllowList: []`,
disabling external connections; generated connectionString references use Render's internal
network. No credentials are hardcoded. API/worker/dispatcher disks are unnecessary: results
and scheduling state live in PostgreSQL, while the paid broker supplies managed persistence.
No Celery result backend or Redis cache is enabled. Broker loss is recovered from PostgreSQL
outbox/reconciliation, not from a result backend.

The non-secret `tracestory-staging-runtime` environment group pins Python 3.13.18 and shares
assembly, retry, lease and database pool settings. Each process has a 2-connection pool plus
1 overflow; allow for the Celery parent/child and temporary administration connections. The
API alone receives a generated 256-bit `TRACESTORY_API_KEYS` value. Workers do not authenticate
to the API and do not receive that secret. Local-mode authentication bypass is disabled.

### Blueprint setup and secrets

1. Review these local changes, then commit/push them separately when authorized. Render
   cannot read uncommitted local edits; the branch is selected, not pinned to b97030a.
2. In Render choose **New > Blueprint**, connect GitHub repository `Mohith-R17/tracestory`,
   select `feature/async-processing-architecture`, and use root `render.yaml`.
3. Use a **new staging Blueprint**, rather than replacing an existing production Blueprint.
   Verify every proposed resource/group is new and staging-named. If any of these names
   already belongs to unrelated resources, stop and rename all corresponding references
   before applying. Do not approve an update/deletion of existing resources.
4. If enabling Groq, privately supply the **same staging `GROQ_API_KEY` independently** to
   `tracestory-staging-api` and `tracestory-staging-worker` when prompted. Both declarations
   use `sync: false`; neither references the other service. The dispatcher has no Groq
   credential. Never import your local .env or reuse production keys. For fallback-only
   creation, follow the unset procedure below; do not invent a placeholder credential.
   Also supply `FRONTEND_ORIGIN`. If the Static Site URL is not yet assigned, use the
   deliberately non-working `https://staging-origin.invalid` temporarily, then replace it
   with the actual frontend origin in step 6. Do not use `*` or allow unrelated origins.
5. Review the six resources, region and charges before applying. New services start, but the
   API stays unready until the one-time database initialization below is complete. Do not
   submit traces or distribute the generated API key during this bootstrap.
6. Copy the Static Site's assigned HTTPS origin (no trailing slash) into API `FRONTEND_ORIGIN`
   through the dashboard and manually redeploy the API. A Static Site cannot be the source
   of a Blueprint `fromService` reference, so this one-time CORS setting is manual (see
   [Render's frontend/backend example](https://github.com/render-examples/pydantic-agents-workflows/blob/main/render.yaml)).
   The frontend's `REACT_APP_API_URL` references the API's `RENDER_EXTERNAL_URL`; its build command appends
   `/api` before CRA compiles. This avoids guessed onrender.com hostnames. No API key or Groq
   secret is embedded in the frontend. The only frontend variables are NODE_VERSION and
   the public API URL.
7. After migration and readiness, retrieve the generated API key privately from the API's
   Render Environment page and enter it in the dashboard **API access key** form. It remains
   in that tab's memory and clears on reload. Keep it out of logs, URLs and frontend builds.
   This grants shared workspace access; per-user roles and tenant isolation are not present.

Render resolves service-variable references at Blueprint sync time. Groq has **no** such
reference: changing one service's key does not update the other. `sync: false` prompts only
on initial creation; later secret updates belong in the dashboard. After adding custom
frontend/API domains, update the corresponding CORS/API variables and rebuild the frontend;
RENDER_EXTERNAL_URL represents the onrender.com URL.
See [Blueprint environment reference](https://render.com/docs/blueprint-spec) and
[default variables](https://render.com/docs/environment-variables).

### Optional Groq: fallback-only, enable, disable and rotate

Groq is optional **in the application**. Focused local tests verify that both an absent
GROQ_API_KEY and the exact empty string return fallback output without constructing a Groq
client or sending a request. The API and Celery worker use this same provider wrapper;
deterministic RCA and usable stored fallbacks do not require a provider key. Whitespace is
not an empty string: do not use spaces or fake values to bypass a dashboard prompt.

The Blueprint independently declares the variable with `sync: false` on both services;
this is manual secret management, **not a Render optional-field guarantee**. Initial
dashboard prompts and acceptance of blank values have not been integration-tested.

* **First creation without Groq:** if the dashboard supports skipping these two optional
  values, leave both unset and verify neither service has a non-empty key. If the initial
  form requires a non-empty value, stop that creation flow. Use a reviewed fallback-only
  Blueprint variant that omits just the two service-level `key: GROQ_API_KEY` / `sync: false`
  declarations before creating resources. No other resource/group/reference needs changing.
  This avoids relying on blank-value acceptance and requires no fake credential. The standard
  declarations can be restored in a later Blueprint revision: Render ignores `sync: false`
  entries on subsequent syncs, so restoring them does not configure a key by itself.
* **Disable after creation:** remove GROQ_API_KEY from **both** services' dashboard
  Environment pages, save and redeploy each service. Also check for any manually attached
  group or secret file that supplies the key; this Blueprint supplies none. Future syncs
  leave these independently managed variables alone and must never restore a cross-service
  Groq reference. Unsetting is the recommended procedure; an exact empty value also works
  in the application if the dashboard accepts and preserves it, which remains unverified.
* **Enable or rotate after creation:** privately add/update the same staging key separately
  on API and worker, then save and deploy each service. A Blueprint resync is unnecessary
  for propagating this secret because there is no propagation link. Verify both services
  load the intended configuration without displaying values. Never place the key in the
  shared runtime group, frontend, YAML, command arguments or logs.

Redeploying a service replaces its environment; an already running provider call may finish
before that process stops. Do not claim a completed disable/rotation until both deployments
have finished. Dashboard operations, first-creation secret prompts, and live provider
connectivity require separate staging verification; no such operations were performed locally.

### One-time staging migration and first-deployment checklist

No build, pre-deploy or start command runs migrations. The checked-in migration head is
`0003`. Do not switch the health check to `/health` to bypass a missing schema: `/ready`
checks database access, schema head and authentication configuration, independently of Redis.

1. Wait for the dedicated PostgreSQL and broker to become available. The Celery worker can
   start with an empty database because startup connects to the broker, not application
   tables. Initial dispatcher missing-table errors and API readiness failures are expected
   until migration. Suspend the dispatcher through Render while initializing; leave the
   worker idle with no published tasks. Keep all application traffic disabled.
2. Open **tracestory-staging-worker > Shell** in the Render dashboard. Paid background workers
   support [dashboard shell access](https://render.com/docs/ssh); this provides an internal
   network path without opening database access publicly or depending on an API deploy that
   cannot yet pass readiness. Confirm the branch/build and inspect its Database environment
   reference privately. It must be the newly created staging database, never an existing one.
3. Verify the target without printing its URL/password, then run the reviewed migration once
   in that worker shell. The following target check reads environment variables only:

   ```sh
   python - <<'PY'
   import os
   from sqlalchemy.engine import make_url
   url = make_url(os.environ['DATABASE_URL'])
   assert url.get_backend_name() in ('postgres', 'postgresql')
   assert url.database == 'tracestory_staging' and url.username == 'tracestory_staging'
   assert url.host and url.host.startswith('dpg-') and url.port in (None, 5432)
   print('Staging target name/user/host format verified; verify its resource binding in Render.')
   PY
   ```

   This does not establish resource identity by itself: verify the actual Render resource
   binding too. A genuinely fresh, empty staging database has no application data to back
   up. If it contains any existing data, stop bootstrap, back it up and validate that backup
   before approving migration. Do not run this procedure against production.

   ```sh
   MIGRATION_DATABASE_URL="$DATABASE_URL" alembic current
   MIGRATION_DATABASE_URL="$DATABASE_URL" alembic upgrade 0003
   MIGRATION_DATABASE_URL="$DATABASE_URL" alembic current
   ```

   Require a successful exit and revision `0003 (head)`. Variable expansion stays in the
   child environment, not process arguments; do not enable shell tracing or echo URLs.
   If validation/migration fails, stop; do not stamp, reset, recreate or downgrade the database.
4. Resume the dispatcher and manually retry/deploy the API if its initial deploy timed out.
   Require `/ready` HTTP 200 and the expected revision. Verify the frontend build uses the
   actual API URL and that browser CORS requests from the actual frontend origin succeed.
5. Using the private generated key, submit a synthetic staging trace, repeat its idempotency
   key, and verify ingestion and per-trace statuses, deterministic RCA, fallback/optional Groq
   explanation, and outbox completion. Check worker and dispatcher logs without request
   headers. `/ready` does not prove broker/worker health: verify actual processing separately.
6. Check bounded polling, late-span reanalysis and controlled broker outage/recovery only in
   staging. Monitor outbox age, terminal failures, broker memory, database storage and CPU.
   Keep automatic deployments disabled until a reviewed release policy exists.

For later releases, pause incoming traffic and affected writers, back up the staging database,
review pending migrations and apply them once from a controlled shell/job before activating
new code. Do not migrate in every worker startup. Prefer a forward fix to a downgrade; restore
from a verified backup only under a separately approved recovery procedure.

This Blueprint has local configuration validation; hosted builds, secret-reference resolution,
initial bootstrap and runtime behavior still require the above staging checks. Preparing these
files does not provision resources, run migrations or certify a live deployment.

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
