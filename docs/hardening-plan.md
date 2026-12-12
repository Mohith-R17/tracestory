# Reliability hardening plan

Work stays on `feature/async-processing-architecture`. Do not read or modify private .env
contents, connect to hosted databases, push, or deploy. Preserve the four original deterministic
RCA functions and the four pre-existing untracked root files.

1. Reproduce the audited defects using isolated regression tests: completed sibling failure,
   queued-but-unstarted recovery, stale publisher ownership, retry backoff, overflow and
   unmanaged regeneration. Keep these assertions as permanent regression coverage.
2. Introduce additive migration 0003 for durable execution starts/failures and incident revision
   evidence. Centralize ownership checks and execution acquisition; commit attempt starts
   before work. Publication recovery never consumes execution budget. Expired execution leases
   count crashes and are bounded. Fence both success and failure publication by claim token.
3. Bound span duration and finite aggregate duration before acceptance writes; validate existing
   spans before analysis/read serialization. Adopt legacy regeneration into revision/generation
   checked processing instead of writing old snapshots directly. Keep RCA formulas unchanged.
4. Protect all /api routes with environment-provided API keys, safe credential rotation,
   PostgreSQL-backed shared rate/concurrency limits, and an explicit loopback-only local mode.
   Integrate browser session credentials and SDK headers without embedding secrets in bundles.
5. Expose historical incident revision separately from current processing state in lists and UI.
   Add /ready for database/schema checks without requiring Redis. Use it for deployment readiness;
   document migration-before-activation and separate worker monitoring.
6. Improve category consistency, parent validation, polling deadlines, SDK budgets and unresolved
   request refresh scope where safe. Add legacy migration preflight checks.
7. Run all isolated backend/frontend/migration checks and real PostgreSQL/Redis Celery integration
   tests, including repeated OS child termination. Use task-owned test infrastructure only.
   Report the exact executed scenarios, failures, limits and remaining readiness blockers.
