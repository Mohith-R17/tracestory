from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import Mock
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from backend.main import app
from backend.database import get_db
from backend.schemas.ingestion import IngestRequest
from backend.models import Span, Incident, TraceSummary, TraceProcessing, IngestionRequest as RequestRecord, OutboxEvent
from backend.messaging.outbox import digest, utcnow
from backend.messaging.dispatcher import dispatch_once
from backend.services.ingestion import accept
from backend.workers.ingestion_tasks import process_ingestion
from backend.workers.explanation_tasks import process_explanation
from backend.workers.reconciliation import reconcile, fail_event
from backend.services.llm import LLMResult


def span(span_id="s1", trace_id="t1", **changes):
    return dict(span_id=span_id, trace_id=trace_id, service_name="payment", operation_name="charge",
                duration_ms=10, status="OK", **changes)


def payload(*spans, complete=True):
    return IngestRequest(spans=list(spans) or [span()], completed_trace_ids=list({s["trace_id"] for s in spans}) if complete and spans else (["t1"] if complete else []))


def factory(db):
    return db.info["test_factory"]


def event(db, kind="ingestion", trace_id="t1", revision=1):
    return db.get(OutboxEvent, digest([kind, trace_id, revision]))


def process(db, trace_id="t1", revision=1):
    db.commit()
    result = process_ingestion(digest(["ingestion", trace_id, revision]), factory(db))
    db.expire_all()
    return result


@pytest.mark.parametrize("change", [{"duration_ms": -1}, {"duration_ms": float("inf")}, {"status": "BAD"}, {"span_id": " "}, {"attributes": {"x": "a" * 17000}}])
def test_invalid_spans(change):
    data = span(); data.update(change)
    with pytest.raises(ValidationError):
        payload(data)


def test_empty_batch():
    with pytest.raises(ValidationError):
        IngestRequest(spans=[])


@pytest.mark.parametrize("spans", [
    [span(parent_id="s1")],
    [span(parent_id="s2"), span("s2", parent_id="s1")],
    [span(parent_id="s2"), span("s2", "t2")],
])
def test_invalid_parent_graph(spans):
    with pytest.raises(ValidationError):
        payload(*spans)


def test_multitrace_and_duplicate_batch(db_session):
    db = db_session
    request = accept(payload(span(), span(), span("s2", "t2")), db)
    assert db.query(Span).count() == 2
    assert request.trace_ids == ["t1", "t2"]
    process(db); process(db, "t2")
    assert db.get(RequestRecord, request.ingestion_id).status == "COMPLETED"
    assert db.get(TraceProcessing, "t2").analysis_outcome == "healthy"


def test_idempotency_and_conflicts(db_session):
    db = db_session
    original = accept(payload(span()), db, "key")
    assert accept(payload(span()), db, "key").ingestion_id == original.ingestion_id
    assert db.query(OutboxEvent).count() == 1
    changed = span(); changed["duration_ms"] = 20
    with pytest.raises(HTTPException) as err:
        accept(payload(changed), db, "key")
    assert err.value.status_code == 409
    with pytest.raises(HTTPException):
        accept(payload(changed), db)
    assert db.query(Span).count() == 1


def test_conflicting_duplicate_within_batch(db_session):
    changed = span(); changed["duration_ms"] = 20
    with pytest.raises(HTTPException):
        accept(payload(span(), changed), db_session)
    assert db_session.query(Span).count() == 0


def test_concurrent_idempotency(db_session):
    make = factory(db_session)
    def submit(_):
        with make() as db:
            return accept(payload(span()), db, "concurrent-key").ingestion_id
    db_session.commit()
    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(submit, range(4)))
    assert len(set(ids)) == 1
    assert db_session.query(Span).count() == 1
    assert db_session.query(OutboxEvent).count() == 1


def test_concurrent_span_duplicates(db_session):
    make = factory(db_session)
    def submit(_):
        with make() as db:
            return accept(payload(span()), db).ingestion_id
    with ThreadPoolExecutor(max_workers=3) as pool:
        assert len(set(pool.map(submit, range(3)))) == 3
    assert db_session.query(Span).count() == 1
    assert db_session.get(TraceProcessing, "t1").data_revision == 1


def test_atomic_acceptance_rolls_back(db_session, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("simulated crash before transaction commit")
    monkeypatch.setattr("backend.services.ingestion.enqueue", fail)
    with pytest.raises(RuntimeError):
        accept(payload(span()), db_session)
    assert db_session.query(Span).count() == 0
    assert db_session.query(RequestRecord).count() == 0
    assert db_session.query(TraceProcessing).count() == 0


def test_late_span_reanalysis_and_stale_task(db_session):
    db = db_session
    accept(payload(span()), db); process(db)
    assert db.get(TraceProcessing, "t1").analysis_outcome == "healthy"
    late = span("s2"); late.update(status="ERROR", duration_ms=500)
    accept(payload(late), db)
    assert db.get(TraceProcessing, "t1").data_revision == 2
    assert process_explanation(digest(["explanation", "t1", 1]), factory(db))["stale"]
    process(db, revision=2)
    assert db.get(TraceProcessing, "t1").analysis_outcome == "incident"
    assert db.get(Incident, "t1").root_cause_span_id == "s2"
    assert db.get(TraceProcessing, "t1").analysis_revision == 2
    assert db.get(TraceSummary, "t1").total_duration_ms == 510


def test_duplicate_worker_delivery(db_session):
    db = db_session
    accept(payload(span()), db); process(db)
    assert process(db)["duplicate"]
    assert db.query(TraceSummary).count() == 1
    assert db.query(OutboxEvent).count() == 2


def test_fallback_before_provider_and_missing_key(db_session, monkeypatch):
    db = db_session
    failed = span(); failed["status"] = "ERROR"
    accept(payload(failed), db); process(db)
    assert db.get(Incident, "t1").explanation
    assert db.get(TraceSummary, "t1").summary
    assert db.get(TraceProcessing, "t1").explanation_source == "fallback"
    provider = Mock(side_effect=AssertionError("provider must not be initialized without key"))
    monkeypatch.setattr("backend.services.llm.Groq", provider)
    process_explanation(digest(["explanation", "t1", 1]), factory(db))
    provider.assert_not_called()
    db.expire_all()
    assert db.get(TraceProcessing, "t1").enrichment_state == "COMPLETED"


def test_assembly_window_and_completion_signal(db_session, monkeypatch):
    db = db_session
    monkeypatch.setattr("backend.services.trace_assembly.ASSEMBLY_IDLE_SECONDS", 30)
    accept(payload(span(parent_id="missing"), complete=False), db)
    assert process(db)["assembling"]
    assert db.get(TraceProcessing, "t1").is_partial
    accept(payload(span(parent_id="missing")), db)
    # Explicit completion adds an immutable immediate event, bypassing the old assembly delay.
    dispatch_once(factory(db), lambda row: process_ingestion(row.event_id, factory(db)))
    db.expire_all()
    assert db.get(TraceProcessing, "t1").is_partial is False


def test_assembly_maximum_bounds_wait(db_session, monkeypatch):
    db = db_session
    monkeypatch.setattr("backend.services.trace_assembly.ASSEMBLY_IDLE_SECONDS", 30)
    accept(payload(span(), complete=False), db)
    state = db.get(TraceProcessing, "t1")
    state.assembly_started_at = utcnow() - timedelta(seconds=120)
    db.commit(); process(db)
    assert db.get(TraceProcessing, "t1").analysis_revision == 1


def test_known_parent_conflict_across_batches(db_session):
    accept(payload(span("parent", "other")), db_session)
    with pytest.raises(HTTPException):
        accept(payload(span(parent_id="parent")), db_session)
    assert db_session.query(Span).count() == 1


def test_dispatch_success_and_duplicate_publication(db_session):
    db = db_session
    accept(payload(span()), db)
    received = []
    assert dispatch_once(factory(db), lambda row: received.append(row.event_id)) == 1
    db.expire_all()
    assert event(db).status == "DELIVERED"
    assert dispatch_once(factory(db), lambda row: received.append(row.event_id)) == 0
    process_ingestion(received[0], factory(db))
    assert process_ingestion(received[0], factory(db))["duplicate"]


def test_failed_publication(db_session):
    db = db_session
    accept(payload(span()), db)
    def broken(_):
        raise ConnectionError("secret-containing URL must not be stored")
    assert dispatch_once(factory(db), broken) == 0
    db.expire_all()
    assert event(db).status == "PENDING"
    assert event(db).last_error == "ConnectionError"
    assert event(db).attempts == 1


@pytest.mark.parametrize("status", ["CLAIMED", "DELIVERED"])
def test_dispatcher_or_worker_crash_recovery(db_session, status):
    db = db_session
    accept(payload(span()), db)
    row = event(db); row.status = status
    row.claimed_until = row.delivered_at = utcnow() - timedelta(hours=1)
    db.commit()
    assert reconcile(factory(db)) == 1
    db.expire_all()
    assert event(db).status == "PENDING"


def test_active_worker_lease_not_reclaimed(db_session):
    db = db_session
    accept(payload(span()), db)
    row = event(db); row.status = "DELIVERED"
    row.delivered_at = utcnow() - timedelta(hours=1)
    row.execution_until = utcnow() + timedelta(seconds=30)
    db.commit()
    assert reconcile(factory(db)) == 0


def test_terminal_failure_records_state(db_session):
    db = db_session
    request = accept(payload(span()), db)
    fail_event(event(db).event_id, "PermanentInvalidData", False, factory(db))
    db.expire_all()
    assert db.get(TraceProcessing, "t1").rca_state == "FAILED"
    assert db.get(RequestRecord, request.ingestion_id).status == "FAILED"


@pytest.mark.parametrize("error", ["RateLimitError", "APITimeoutError"])
def test_enrichment_retry_keeps_fallback(db_session, monkeypatch, error):
    db = db_session
    accept(payload(span()), db); process(db)
    monkeypatch.setattr("backend.workers.explanation_tasks.summary_result", lambda _: LLMResult(False, "fallback", retryable=True, error=error))
    process_explanation(digest(["explanation", "t1", 1]), factory(db))
    db.expire_all()
    assert event(db, "explanation").status == "PENDING"
    assert db.get(TraceProcessing, "t1").enrichment_state == "RETRYING"
    assert db.get(TraceProcessing, "t1").summary_state == "COMPLETED"
    assert db.get(TraceSummary, "t1").summary != "fallback"


def test_successful_enrichment_and_duplicate(db_session, monkeypatch):
    db = db_session
    accept(payload(span()), db); process(db)
    mock = Mock(return_value=LLMResult(True, "AI summary", "groq"))
    monkeypatch.setattr("backend.workers.explanation_tasks.summary_result", mock)
    process_explanation(digest(["explanation", "t1", 1]), factory(db))
    assert process_explanation(digest(["explanation", "t1", 1]), factory(db))["duplicate"]
    db.expire_all()
    assert db.get(TraceSummary, "t1").summary == "AI summary"
    assert db.get(TraceProcessing, "t1").summary_source == "groq"
    assert mock.call_count == 1


def test_stale_provider_result_cannot_overwrite(db_session, monkeypatch):
    db = db_session
    accept(payload(span()), db); process(db)
    def arriving(_):
        with factory(db)() as other:
            accept(payload(span("late")), other)
        return LLMResult(True, "obsolete", "groq")
    monkeypatch.setattr("backend.workers.explanation_tasks.summary_result", arriving)
    assert process_explanation(digest(["explanation", "t1", 1]), factory(db))["stale"]
    db.expire_all()
    assert db.get(TraceSummary, "t1").summary != "obsolete"


def test_async_http_contract_and_validation(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        with TestClient(app) as client:
            response = client.post("/api/v2/ingest", json=payload(span()).model_dump(), headers={"Idempotency-Key": "http-key"})
            assert response.status_code == 202
            request = response.json()
            assert request["status"] == "ACCEPTED"
            assert client.post("/api/v2/ingest", json=payload(span()).model_dump(), headers={"Idempotency-Key": "http-key"}).json()["ingestion_id"] == request["ingestion_id"]
            assert client.get(request["status_url"]).status_code == 200
            assert client.get("/api/traces/t1/processing").json()["data_revision"] == 1
            assert client.post("/api/v2/ingest", json={"spans": []}).status_code == 422
            assert client.get("/api/ingestions/missing").status_code == 404
            assert client.get("/api/traces/missing/processing").status_code == 404
            process(db_session)
            assert client.get(request["status_url"]).json()["status"] == "COMPLETED"
            assert client.get("/api/traces/t1/processing").json()["analysis_outcome"] == "healthy"
    finally:
        app.dependency_overrides.clear()


def test_duplicate_after_completion_does_not_reanalyze(db_session):
    accept(payload(span()), db_session); process(db_session)
    count = db_session.query(OutboxEvent).count()
    record = accept(payload(span()), db_session)
    assert record.status == "COMPLETED"
    assert db_session.get(TraceProcessing, "t1").data_revision == 1
    assert db_session.query(OutboxEvent).count() == count


def test_legacy_span_adoption_preserves_rows(db_session):
    db_session.add(Span(**span(), category="general"))
    db_session.commit()
    accept(payload(span()), db_session); process(db_session)
    assert db_session.query(Span).count() == 1
    assert db_session.get(TraceProcessing, "t1").analysis_revision == 1


def test_regeneration_is_durable_and_invalidates_old_generation(db_session):
    from backend.routers.summary import regenerate_summary
    db = db_session
    accept(payload(span()), db); process(db)
    text = db.get(TraceSummary, "t1").summary
    response = regenerate_summary("t1", db)
    assert response["pending"] and response["summary"] == text
    assert process_explanation(digest(["explanation", "t1", 1]), factory(db))["stale"]
    db.expire_all()
    assert db.get(TraceSummary, "t1").summary == text
    assert db.get(TraceProcessing, "t1").enrichment_generation == 1


def test_raw_payload_limit_before_validation(db_session, monkeypatch):
    monkeypatch.setattr("backend.middleware.MAX_PAYLOAD_BYTES", 32)
    with TestClient(app) as client:
        response = client.post("/api/v2/ingest", content=b"x" * 33, headers={"Origin": "http://localhost:3000"})
        assert response.status_code == 413
        assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_explicit_category_in_attributes_is_preserved(db_session):
    item = span(); item["attributes"] = {"category": "banking"}
    accept(payload(item), db_session)
    assert db_session.get(Span, "s1").category == "banking"


def test_operator_retry_recovers_terminal_failure(db_session):
    from backend.workers.reconciliation import retry_failed
    db = db_session
    record = accept(payload(span()), db)
    event_id = digest(["ingestion", "t1", 1])
    fail_event(event_id, "CorrectedConfigurationError", False, factory(db))
    retry_failed(event_id, factory(db))
    process(db)
    assert db.get(RequestRecord, record.ingestion_id).status == "COMPLETED"
    assert db.get(TraceProcessing, "t1").failed_stage is None


def test_unchanged_request_does_not_lock_existing_worker_event(db_session, monkeypatch):
    accept(payload(span(), complete=False), db_session)
    monkeypatch.setattr("backend.services.ingestion.enqueue", Mock(side_effect=AssertionError("must not reinsert the existing event")))
    accept(payload(span(), complete=False), db_session)
    assert db_session.query(OutboxEvent).count() == 1


def test_new_revision_invalidates_category_enrichment(db_session, monkeypatch):
    db = db_session
    classify = Mock(side_effect=[LLMResult(True, "retail", "groq"), LLMResult(True, "banking", "groq")])
    monkeypatch.setattr("backend.workers.explanation_tasks.classification_result", classify)
    accept(payload(span()), db); process(db)
    process_explanation(digest(["explanation", "t1", 1]), factory(db))
    db.expire_all()
    assert db.get(TraceProcessing, "t1").category_recommendation == "retail"
    accept(payload(span("late")), db)
    assert db.get(TraceProcessing, "t1").category_recommendation is None
    assert db.get(TraceProcessing, "t1").analysis_outcome is None
    process(db, revision=2)
    process_explanation(digest(["explanation", "t1", 2]), factory(db))
    db.expire_all()
    assert db.get(TraceProcessing, "t1").category_recommendation == "banking"
    assert classify.call_count == 2
