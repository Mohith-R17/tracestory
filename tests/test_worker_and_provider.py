import time
from unittest.mock import Mock
import pytest
from celery.contrib.testing.worker import start_worker
from backend.models import TraceProcessing, OutboxEvent, TraceSummary
from backend.services.llm import complete
from backend.services import cache
from backend.workers.celery_app import celery_app
from backend.workers import ingestion_tasks, explanation_tasks
from backend.workers.reconciliation import fail_event
from backend.messaging.dispatcher import dispatch_once
from backend.messaging.outbox import digest, utcnow
from backend.services.ingestion import accept
from backend.schemas.ingestion import IngestRequest


def request():
    return IngestRequest(spans=[dict(span_id="worker-s", trace_id="worker-t", service_name="svc",
        operation_name="op", duration_ms=20, status="ERROR")], completed_trace_ids=["worker-t"])


def test_actual_celery_worker_roundtrip_memory_transport(db_session, monkeypatch):
    factory = db_session.info["test_factory"]
    original_ingest, original_explain = ingestion_tasks.process_ingestion, explanation_tasks.process_explanation
    monkeypatch.setattr(ingestion_tasks, "process_ingestion", lambda event_id: original_ingest(event_id, factory))
    monkeypatch.setattr(explanation_tasks, "process_explanation", lambda event_id: original_explain(event_id, factory))
    accept(request(), db_session)
    with start_worker(celery_app, pool="solo", concurrency=1, queues=["ingestion", "enrichment"],
                      perform_ping_check=False, loglevel="CRITICAL", shutdown_timeout=10):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            dispatch_once(factory)
            with factory() as db:
                state = db.get(TraceProcessing, "worker-t")
                if state.enrichment_state == "COMPLETED":
                    assert state.analysis_outcome == "incident"
                    assert state.explanation_source == "fallback"
                    assert db.get(TraceSummary, "worker-t").summary
                    break
            time.sleep(0.1)
        else:
            pytest.fail("Celery worker did not finish the outbox-driven workflow")


@pytest.mark.parametrize("code,retryable", [(429, True), (503, True), (400, False), (401, False)])
def test_provider_failure_classification(monkeypatch, code, retryable):
    monkeypatch.setenv("GROQ_API_KEY", "test-only-not-a-real-key")
    class ProviderFailure(Exception):
        status_code = code
    provider = Mock()
    provider.chat.completions.create.side_effect = ProviderFailure("must not leak this")
    monkeypatch.setattr("backend.services.llm.Groq", Mock(return_value=provider))
    result = complete("bounded evidence", "safe fallback")
    assert result.output == "safe fallback"
    assert result.retryable is retryable
    assert result.error == "ProviderFailure"


def test_prompt_bound_and_no_internal_provider_retries(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-only-not-a-real-key")
    provider = Mock()
    provider.chat.completions.create.return_value.choices = [Mock(message=Mock(content="Observed result"))]
    constructor = Mock(return_value=provider)
    monkeypatch.setattr("backend.services.llm.Groq", constructor)
    assert complete("x" * 50000, "fallback").source == "groq"
    assert constructor.call_args.kwargs["max_retries"] == 0
    assert len(provider.chat.completions.create.call_args.kwargs["messages"][0]["content"]) <= 12000


def test_cache_failure_is_disposable(monkeypatch):
    unavailable = Mock(side_effect=ConnectionError("credentials must not be logged"))
    monkeypatch.setattr(cache, "client", unavailable)
    assert cache.get("revision-key") is None
    assert cache.put("revision-key", {"summary": "text"}) is None


def test_cache_revision_keys_and_ttl(db_session, monkeypatch):
    factory = db_session.info["test_factory"]
    accept(request(), db_session)
    state = db_session.get(TraceProcessing, "worker-t")
    assert cache.summary_key(state) is None
    ingestion_tasks.process_ingestion(digest(["ingestion", "worker-t", 1]), factory)
    db_session.expire_all()
    state = db_session.get(TraceProcessing, "worker-t")
    key = cache.summary_key(state)
    assert ":1:fallback:" in key
    redis = Mock(); monkeypatch.setattr(cache, "client", lambda: redis)
    monkeypatch.setenv("CACHE_TTL_SECONDS", "99999")
    cache.put(key, {"summary": "okay"})
    assert redis.setex.call_args.args[1] == 300
    state.data_revision = 2
    assert cache.summary_key(state) is None


def test_retry_exhaustion_keeps_rca(db_session, monkeypatch):
    from backend.workers import reconciliation
    monkeypatch.setattr(reconciliation, "MAX_ATTEMPTS", 2)
    factory = db_session.info["test_factory"]
    accept(request(), db_session)
    ingestion_tasks.process_ingestion(digest(["ingestion", "worker-t", 1]), factory)
    event_id = digest(["explanation", "worker-t", 1])
    fail_event(event_id, "APITimeoutError", True, factory)
    fail_event(event_id, "APITimeoutError", True, factory)
    db_session.expire_all()
    state = db_session.get(TraceProcessing, "worker-t")
    assert state.enrichment_state == "FAILED"
    assert state.rca_state == state.explanation_state == "COMPLETED"
    assert db_session.get(OutboxEvent, event_id).status == "FAILED"


def test_broker_accepted_then_connection_failed_is_safe(db_session):
    factory = db_session.info["test_factory"]
    accept(request(), db_session)
    def ambiguous_publication(event):
        ingestion_tasks.process_ingestion(event.event_id, factory)
        raise ConnectionError("broker accepted but reply was lost")
    dispatch_once(factory, ambiguous_publication)
    db_session.expire_all()
    event = db_session.get(OutboxEvent, digest(["ingestion", "worker-t", 1]))
    assert event.processed_at is not None
    assert event.status == "COMPLETED"


def test_concurrent_dispatchers_claim_once(db_session):
    from concurrent.futures import ThreadPoolExecutor
    factory = db_session.info["test_factory"]
    accept(request(), db_session)
    calls = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: dispatch_once(factory, lambda row: calls.append(row.event_id)), range(3)))
    assert sum(results) == 1
    assert len(calls) == 1


def test_old_execution_failure_does_not_clear_new_claim(db_session):
    factory = db_session.info["test_factory"]
    accept(request(), db_session)
    event_id = digest(["ingestion", "worker-t", 1])
    event = db_session.get(OutboxEvent, event_id)
    event.execution_token = "new-owner"
    db_session.commit()
    fail_event(event_id, "OldOwnerError", True, factory, execution_token="old-owner")
    db_session.expire_all()
    assert db_session.get(OutboxEvent, event_id).execution_token == "new-owner"


def test_permanent_provider_failure_is_recorded_and_retryable_by_operator(db_session, monkeypatch):
    from backend.services.llm import LLMResult
    from backend.workers.reconciliation import retry_failed
    factory = db_session.info["test_factory"]
    accept(request(), db_session)
    ingestion_tasks.process_ingestion(digest(["ingestion", "worker-t", 1]), factory)
    event_id = digest(["explanation", "worker-t", 1])
    monkeypatch.setattr(explanation_tasks, "summary_result", lambda _: LLMResult(False, "fallback", error="AuthenticationError"))
    explanation_tasks.process_explanation(event_id, factory)
    db_session.expire_all()
    assert db_session.get(OutboxEvent, event_id).status == "FAILED"
    assert db_session.get(TraceProcessing, "worker-t").summary_state == "COMPLETED"
    assert db_session.get(TraceSummary, "worker-t").summary != "fallback"
    retry_failed(event_id, factory)
    db_session.expire_all()
    assert db_session.get(OutboxEvent, event_id).status == "PENDING"
