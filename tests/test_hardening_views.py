from datetime import timedelta
from unittest.mock import Mock
import pytest
from fastapi import HTTPException
from backend.models import Span, TraceProcessing, TraceSummary, OutboxEvent
from backend.messaging.outbox import digest, utcnow
from backend.schemas.ingestion import IngestRequest
from backend.services.ingestion import accept
from backend.services.numeric import validated_total
from backend.routers.traces import get_all_traces
from backend.routers.incidents import get_all_incidents
from backend.routers.summary import regenerate_summary, get_summary
from backend.workers.ingestion_tasks import process_ingestion


def span(identifier="s", trace="t", **extra):
    data = dict(span_id=identifier, trace_id=trace, service_name="svc", operation_name="op", duration_ms=20, status="ERROR")
    return {**data, **extra}


def test_stale_incident_is_preserved_but_not_current(db_session):
    db = db_session; factory = db.info["test_factory"]
    accept(IngestRequest(spans=[span()], completed_trace_ids=["t"]), db)
    process_ingestion(digest(["ingestion", "t", 1]), factory)
    accept(IngestRequest(spans=[span("late")]), db)
    trace = get_all_traces(db)[0]
    assert trace["incident"] is False and trace["severity"] is None
    assert trace["historical_incident"]["severity"]
    incident = get_all_incidents(db)[0]
    assert incident["stale"] is True and incident["current"] is False
    assert incident["analysis_revision"] == 1
    assert incident["processing"]["data_revision"] == 2


def test_legacy_regeneration_adopts_tracking_without_synchronous_groq(db_session, monkeypatch):
    db = db_session; factory = db.info["test_factory"]
    db.add(Span(**span(), category="general"))
    db.add(TraceSummary(trace_id="t", summary="keep original", category="general"))
    db.commit()
    provider = Mock(side_effect=AssertionError("regeneration must use a fenced worker"))
    monkeypatch.setattr("backend.routers.summary.generate_summary", provider)
    response = regenerate_summary("t", db)
    assert response == {"trace_id": "t", "summary": "keep original", "pending": True}
    assert db.get(TraceProcessing, "t").data_revision == 1
    accept(IngestRequest(spans=[span("late")], completed_trace_ids=["t"]), db)
    assert process_ingestion(digest(["ingestion", "t", 1]), factory)["stale"]
    process_ingestion(digest(["ingestion", "t", 2]), factory)
    db.expire_all()
    assert db.get(TraceSummary, "t").total_duration_ms == 40
    provider.assert_not_called()


def test_lazy_legacy_summary_does_not_create_an_unfenced_writer(db_session, monkeypatch):
    db = db_session
    db.add(Span(**span(), category="general")); db.commit()
    provider = Mock(side_effect=AssertionError("read must use the revision-aware worker"))
    monkeypatch.setattr("backend.routers.summary.generate_summary", provider)
    result = get_summary("t", db)
    assert result["pending"] and result["summary"] and result["source"] == "fallback"
    assert db.get(TraceSummary, "t") is None
    assert db.get(TraceProcessing, "t").data_revision == 1
    provider.assert_not_called()


def test_finite_aggregate_guard_and_no_partial_acceptance(db_session, monkeypatch):
    import backend.services.numeric as numeric
    monkeypatch.setattr(numeric, "MAX_TRACE_DURATION_MS", 30)
    accept(IngestRequest(spans=[span()]), db_session)
    with pytest.raises(HTTPException) as error:
        accept(IngestRequest(spans=[span("late")]), db_session)
    assert error.value.status_code == 422
    assert db_session.query(Span).count() == 1
    monkeypatch.setattr(numeric, "MAX_SPAN_DURATION_MS", 1e308)
    monkeypatch.setattr(numeric, "MAX_TRACE_DURATION_MS", float("inf"))
    with pytest.raises(ValueError):
        validated_total([span(duration_ms=1e308), span("overflow", duration_ms=1e308)])


def test_late_parent_cannot_create_cross_trace_edge(db_session):
    accept(IngestRequest(spans=[span("child", parent_id="parent")]), db_session)
    with pytest.raises(HTTPException):
        accept(IngestRequest(spans=[span("parent", "other", parent_id=None)]), db_session)
    assert db_session.query(Span).count() == 1


def test_trace_category_is_independent_of_batch_boundaries(db_session):
    db = db_session; factory = db.info["test_factory"]
    accept(IngestRequest(spans=[span("auth", "split", service_name="auth")]), db)
    accept(IngestRequest(spans=[span("ledger", "split", service_name="ledger")], completed_trace_ids=["split"]), db)
    process_ingestion(digest(["ingestion", "split", 2]), factory)
    accept(IngestRequest(spans=[span("auth2", "whole", service_name="auth"), span("ledger2", "whole", service_name="ledger")], completed_trace_ids=["whole"]), db)
    process_ingestion(digest(["ingestion", "whole", 1]), factory)
    db.expire_all()
    assert db.get(TraceSummary, "split").category == db.get(TraceSummary, "whole").category == "banking"
