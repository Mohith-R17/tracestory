"""Permanent regressions for the production-readiness audit (isolated fixtures only)."""
from datetime import timedelta
from unittest.mock import Mock
import pytest
from pydantic import ValidationError
from backend.models import OutboxEvent, TraceProcessing, TraceSummary, Span
from backend.messaging.outbox import digest, utcnow
from backend.messaging.dispatcher import dispatch_once
from backend.services.ingestion import accept
from backend.schemas.ingestion import IngestRequest
from backend.workers.ingestion_tasks import process_ingestion
from backend.workers.explanation_tasks import process_explanation
from backend.workers.reconciliation import fail_event, reconcile


def request(complete=True):
    return IngestRequest(spans=[dict(span_id="s", trace_id="t", service_name="svc", operation_name="op",
                                   duration_ms=20, status="ERROR")], completed_trace_ids=["t"] if complete else [])


def test_completed_rca_survives_sibling_failure(db_session):
    db = db_session; factory = db.info["test_factory"]
    accept(request(), db)
    process_ingestion(digest(["ingestion", "t", 1]), factory)
    db.add(OutboxEvent(event_id="sibling", event_type="ingestion", aggregate_id="t", payload={"revision": 1},
                       status="PENDING", next_attempt_at=utcnow()))
    db.commit()
    fail_event("sibling", "PublicationFailed", False, factory)
    db.expire_all()
    assert db.get(TraceProcessing, "t").rca_state == "COMPLETED"
    assert db.get(OutboxEvent, "sibling").processed_at is not None


def test_queue_wait_never_spends_execution_budget(db_session):
    db = db_session; factory = db.info["test_factory"]
    accept(request(), db)
    event_id = digest(["ingestion", "t", 1])
    for _ in range(8):
        row = db.get(OutboxEvent, event_id)
        row.status, row.delivered_at = "DELIVERED", utcnow() - timedelta(hours=1)
        row.next_attempt_at = utcnow() - timedelta(hours=1)
        db.commit()
        reconcile(factory)
        db.expire_all()
    assert db.get(OutboxEvent, event_id).status != "FAILED"
    assert db.get(OutboxEvent, event_id).execution_attempts == 0
    process_ingestion(event_id, factory)
    db.expire_all()
    assert db.get(TraceProcessing, "t").rca_state == "COMPLETED"


def test_duplicate_cannot_bypass_provider_backoff(db_session, monkeypatch):
    db = db_session; factory = db.info["test_factory"]
    accept(request(), db)
    process_ingestion(digest(["ingestion", "t", 1]), factory)
    event_id = digest(["explanation", "t", 1])
    row = db.get(OutboxEvent, event_id); row.next_attempt_at = utcnow() + timedelta(minutes=10)
    db.commit()
    provider = Mock(side_effect=AssertionError("provider must not run before due time"))
    monkeypatch.setattr("backend.workers.explanation_tasks.summary_result", provider)
    result = process_explanation(event_id, factory)
    assert result.get("deferred")
    provider.assert_not_called()


def test_extreme_finite_durations_rejected():
    for duration in (1e308, float("inf"), float("nan")):
        raw = request().model_dump(); raw["spans"][0]["duration_ms"] = duration
        with pytest.raises(ValidationError):
            IngestRequest(**raw)


def test_expired_publisher_cannot_fail_new_owner(db_session, monkeypatch):
    db = db_session; factory = db.info["test_factory"]
    accept(request(), db)
    event_id = digest(["ingestion", "t", 1])
    row = db.get(OutboxEvent, event_id); row.attempts = 10
    db.commit()
    def old_publisher(_):
        with factory() as newer:
            event = newer.get(OutboxEvent, event_id)
            event.claim_token = "new-publisher"
            event.status = "CLAIMED"
            event.claimed_until = utcnow() + timedelta(minutes=5)
            newer.commit()
        raise ConnectionError("old publisher reply")
    dispatch_once(factory, old_publisher)
    db.expire_all()
    row = db.get(OutboxEvent, event_id)
    assert row.status == "CLAIMED" and row.claim_token == "new-publisher"
    assert db.get(TraceProcessing, "t").rca_state != "FAILED"
