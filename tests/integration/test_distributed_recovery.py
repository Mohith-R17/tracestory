from datetime import timedelta
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from fastapi.testclient import TestClient
from backend.main import app
from backend.database import get_db
from backend.models import Span, TraceSummary, OutboxEvent, TraceProcessing
from backend.schemas.ingestion import IngestRequest
from backend.services.ingestion import accept
from backend.messaging.outbox import digest, utcnow
from backend.messaging.dispatcher import dispatch_once, publish
from backend.workers.reconciliation import reconcile
from integration.conftest import wait_until


def payload(trace="normal", identifier="s", duration=20):
    return IngestRequest(spans=[dict(span_id=identifier, trace_id=trace, service_name="svc", operation_name="op",
        duration_ms=duration, status="ERROR")], completed_trace_ids=[trace])


def state_of(env, trace):
    with env.factory() as db:
        return db.get(TraceProcessing, trace)


def pump(env):
    reconcile(env.factory)
    dispatch_once(env.factory)


def test_real_redis_backlog_survives_repeated_recovery(distributed):
    env = distributed
    with env.factory() as db:
        accept(payload(), db)
    event_id = digest(["ingestion", "normal", 1])
    for _ in range(8):
        dispatch_once(env.factory)
        with env.factory() as db:
            event = db.get(OutboxEvent, event_id)
            assert event.execution_starts == event.execution_failures == 0
            event.delivered_at = utcnow() - timedelta(hours=1)
            db.commit()
        reconcile(env.factory)
    assert env.redis.llen("ingestion") >= 8  # actual duplicate messages, no worker existed yet
    env.start()
    wait_until(lambda: (pump(env) or True) and state_of(env, "normal").enrichment_state == "COMPLETED")
    with env.factory() as db:
        event = db.get(OutboxEvent, event_id)
        assert event.execution_starts == 1 and event.execution_failures == 0
        assert db.get(TraceProcessing, "normal").analysis_revision == 1


def test_actual_prefork_child_crashes_have_a_durable_bound(distributed):
    env = distributed
    _, log = env.start()
    with env.factory() as db:
        accept(payload("poison-trace"), db)
    event_id = digest(["ingestion", "poison-trace", 1])
    for number in range(1, 4):
        dispatch_once(env.factory)
        def child_started():
            with env.factory() as db:
                event = db.get(OutboxEvent, event_id)
                return event.execution_starts == number
        wait_until(child_started)
        wait_until(lambda: log.read_text().count("exitcode 73") >= number)
        # The child really exits with status 73. Expire its SQL lease to advance the recovery
        # clock without waiting 180 real seconds; acquiring this row also waits for rollback.
        with env.factory() as db:
            event = db.query(OutboxEvent).filter_by(event_id=event_id).with_for_update().one()
            event.execution_until = utcnow() - timedelta(seconds=1)
            db.commit()
        reconcile(env.factory)
        with env.factory() as db:
            event = db.get(OutboxEvent, event_id)
            assert event.execution_failures == number
            event.next_attempt_at = utcnow()
            db.commit()
    with env.factory() as db:
        event = db.get(OutboxEvent, event_id)
        assert event.execution_starts == 3 and event.status == "FAILED"
        assert db.get(TraceProcessing, "poison-trace").rca_state == "FAILED"
    wait_until(lambda: log.read_text().count("exitcode 73") >= 3)
    with env.factory() as db:
        accept(payload("healthy-after-crash", "healthy-s"), db)
    wait_until(lambda: (pump(env) or True) and state_of(env, "healthy-after-crash").enrichment_state == "COMPLETED")


def test_actual_broker_publish_with_expired_owner_reply(distributed):
    env = distributed
    with env.factory() as db:
        accept(payload(), db)
    event_id = digest(["ingestion", "normal", 1])
    old_published, release_old = threading.Event(), threading.Event()
    def ambiguous(event):
        publish(event)  # real Redis LPUSH succeeds
        old_published.set()
        assert release_old.wait(10)
        raise ConnectionError("lost old publisher acknowledgement")
    old = threading.Thread(target=lambda: dispatch_once(env.factory, ambiguous))
    old.start()
    assert old_published.wait(5)
    with env.factory() as db:
        event = db.get(OutboxEvent, event_id)
        event.claimed_until = utcnow() - timedelta(seconds=1)
        db.commit()
    reconcile(env.factory)
    dispatch_once(env.factory)  # a new owner publishes a second real copy
    release_old.set(); old.join(timeout=10)
    with env.factory() as db:
        event = db.get(OutboxEvent, event_id)
        assert event.status == "DELIVERED" and event.execution_failures == 0
    env.start()
    wait_until(lambda: (pump(env) or True) and state_of(env, "normal").enrichment_state == "COMPLETED")


def test_real_duplicate_explanation_messages_respect_retry_backoff(distributed):
    env = distributed
    from backend.workers.ingestion_tasks import process_ingestion
    from backend.workers.celery_app import celery_app
    with env.factory() as db:
        accept(payload(), db)
    process_ingestion(digest(["ingestion", "normal", 1]), env.factory)
    event_id = digest(["explanation", "normal", 1])
    with env.factory() as db:
        event = db.get(OutboxEvent, event_id)
        event.next_attempt_at = utcnow() + timedelta(minutes=10)
        db.commit()
    for _ in range(4):
        celery_app.send_task("tracestory.explanation", args=[event_id], queue="enrichment")
    _, log = env.start()
    wait_until(lambda: log.read_text().count("'deferred': True") >= 4)
    with env.factory() as db:
        event = db.get(OutboxEvent, event_id)
        assert event.execution_starts == event.execution_failures == 0
        assert event.status == "PENDING" and event.processed_at is None
        event.next_attempt_at = utcnow()
        db.commit()
    wait_until(lambda: (pump(env) or True) and state_of(env, "normal").enrichment_state == "COMPLETED")
    with env.factory() as db:
        assert db.get(OutboxEvent, event_id).execution_starts == 1


def test_legacy_regeneration_race_with_real_redis_and_local_groq_http(distributed):
    env = distributed
    started, release = threading.Event(), threading.Event()
    blocked = [False]
    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            prompt = body["messages"][0]["content"]
            answer = "general" if prompt.startswith("Classify") else "current result"
            if "Write a 2-3 sentence" in prompt and not blocked[0]:
                blocked[0] = True
                started.set(); release.wait(10)
                answer = "obsolete legacy snapshot"
            data = json.dumps({"id": "test", "object": "chat.completion", "created": 0, "model": "test",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": answer}, "finish_reason": "stop"}]}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    from backend.routers.summary import regenerate_summary
    try:
        env.start(concurrency=2, provider_url=f"http://127.0.0.1:{server.server_port}/openai/v1/")
        with env.factory() as db:
            db.add(Span(**payload("legacy-race").spans[0].model_dump()))
            db.add(TraceSummary(trace_id="legacy-race", summary="original", category="general")); db.commit()
            regenerate_summary("legacy-race", db)
        wait_until(lambda: (pump(env) or True) and state_of(env, "legacy-race").analysis_revision == 1)
        dispatch_once(env.factory)
        assert started.wait(10)
        def get_test_db():
            with env.factory() as db:
                yield db
        app.dependency_overrides[get_db] = get_test_db
        with TestClient(app) as http:
            assert http.post("/api/v2/ingest", json=payload("legacy-race", "late", 30).model_dump()).status_code == 202
        wait_until(lambda: (pump(env) or True) and state_of(env, "legacy-race").analysis_revision == 2)
        release.set()
        old_event = digest(["explanation", "legacy-race", 1])
        def old_finished():
            with env.factory() as db:
                return db.get(OutboxEvent, old_event).processed_at is not None
        wait_until(old_finished)
        with env.factory() as db:
            summary = db.get(TraceSummary, "legacy-race")
            assert summary.total_duration_ms == 50
            assert summary.summary != "obsolete legacy snapshot"
    finally:
        release.set(); server.shutdown(); thread.join(timeout=3); server.server_close()
        app.dependency_overrides.clear()
