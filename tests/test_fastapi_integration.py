import os
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from backend.models import Base, Span, Incident, TraceSummary
from backend.routers.ingest import ingest_spans, IngestRequest, SpanInput
from backend.routers.incidents import get_incident_detail, get_all_incidents
from backend.services.rca import generate_rca_explanation

@pytest.fixture
def db_session(tmp_path):
    db_file = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()

def test_scenario_1_healthy_trace(db_session):
    """
    Test 1: Healthy trace
    - No ERROR spans.
    - No incident thresholds crossed.
    - Expected: 'No incident detected' plus a performance insight.
    """
    trace_id = "trace-healthy-001"
    payload = IngestRequest(spans=[
        SpanInput(span_id="h1", trace_id=trace_id, parent_id=None, service_name="api-gateway", operation_name="request", duration_ms=50.0, status="OK"),
        SpanInput(span_id="h2", trace_id=trace_id, parent_id="h1", service_name="auth-service", operation_name="verify", duration_ms=40.0, status="OK"),
        SpanInput(span_id="h3", trace_id=trace_id, parent_id="h1", service_name="user-service", operation_name="get_profile", duration_ms=60.0, status="OK"),
    ])
    ingest_spans(payload, db_session)

    res = get_incident_detail(trace_id, db_session)
    assert res["incident"] is False
    assert res["performance_insight"] is not None
    assert res["performance_insight"]["service_name"] == "user-service"
    assert res["performance_insight"]["operation_name"] == "get_profile"
    assert res["performance_insight"]["duration_ms"] == 60.0
    assert "user-service" in res["performance_insight"]["explanation"]
    assert "did not meet the configured incident detection thresholds" in res["performance_insight"]["explanation"]

def test_scenario_2_latency_incident(db_session):
    """
    Test 2: Latency incident
    - A span contributes at least 70% of total duration.
    - Total duration exceeds 150 ms.
    - Expected: Incident detected, severity, root cause and explanation displayed.
    """
    trace_id = "trace-latency-002"
    payload = IngestRequest(spans=[
        SpanInput(span_id="l1", trace_id=trace_id, parent_id=None, service_name="api-gateway", operation_name="checkout", duration_ms=200.0, status="OK"),
        SpanInput(span_id="l2", trace_id=trace_id, parent_id="l1", service_name="payment-service", operation_name="process_payment", duration_ms=800.0, status="OK"),
    ])
    ingest_spans(payload, db_session)

    res = get_incident_detail(trace_id, db_session)
    assert res["incident"] is True
    assert res["root_cause"]["service_name"] == "payment-service"
    assert res["root_cause"]["operation_name"] == "process_payment"
    assert res["evidence"]["status"] == "OK"
    assert res["evidence"]["latency_percentage"] >= 70
    assert res["explanation"] is not None

def test_scenario_3_error_incident(db_session):
    """
    Test 3: Error incident
    - At least one span has status ERROR.
    - Expected: Incident detected and error-based RCA displayed.
    """
    trace_id = "trace-error-003"
    payload = IngestRequest(spans=[
        SpanInput(span_id="e1", trace_id=trace_id, parent_id=None, service_name="api-gateway", operation_name="checkout", duration_ms=100.0, status="OK"),
        SpanInput(span_id="e2", trace_id=trace_id, parent_id="e1", service_name="inventory-service", operation_name="reserve_stock", duration_ms=50.0, status="ERROR", attributes={"error": "out_of_stock"}),
    ])
    ingest_spans(payload, db_session)

    res = get_incident_detail(trace_id, db_session)
    assert res["incident"] is True
    assert res["root_cause"]["service_name"] == "inventory-service"
    assert res["root_cause"]["operation_name"] == "reserve_stock"
    assert res["evidence"]["status"] == "ERROR"
    assert "reserve_stock" in res["explanation"]

def test_scenario_4_multiple_errors(db_session):
    """
    Test 4: Multiple errors
    - Multiple spans have ERROR status.
    - Expected: Correct incident severity and RCA information.
    """
    trace_id = "trace-multierr-004"
    payload = IngestRequest(spans=[
        SpanInput(span_id="m1", trace_id=trace_id, parent_id=None, service_name="api-gateway", operation_name="checkout", duration_ms=1600.0, status="OK"),
        SpanInput(span_id="m2", trace_id=trace_id, parent_id="m1", service_name="order-service", operation_name="create_order", duration_ms=800.0, status="ERROR", attributes={"error": "order_failed"}),
        SpanInput(span_id="m3", trace_id=trace_id, parent_id="m2", service_name="db-service", operation_name="commit_tx", duration_ms=700.0, status="ERROR", attributes={"error": "deadlock"}),
    ])
    ingest_spans(payload, db_session)

    res = get_incident_detail(trace_id, db_session)
    assert res["incident"] is True
    # Multiple errors + >50% max pct + >1500 total duration = CRITICAL
    assert res["severity"] == "CRITICAL"
    assert res["root_cause"]["service_name"] in ["order-service", "db-service"]
    assert res["evidence"]["status"] == "ERROR"

def test_scenario_5_groq_unavailable(db_session):
    """
    Test 5: Groq unavailable
    - Simulate timeout or API failure.
    - Expected: Deterministic fallback explanation is displayed.
    """
    old_key = os.environ.get("GROQ_API_KEY")
    if "GROQ_API_KEY" in os.environ:
        del os.environ["GROQ_API_KEY"]

    try:
        root_cause = {
            "span_id": "span-f",
            "service_name": "billing-service",
            "operation_name": "charge",
            "duration_ms": 300.0,
            "status": "ERROR",
            "latency_percentage": 75,
            "attributes": {"error": "gateway_timeout"}
        }
        explanation = generate_rca_explanation(root_cause, 400.0, has_error=True)
        assert "billing-service" in explanation
        assert "charge" in explanation
        assert "gateway_timeout" in explanation
        assert "75%" in explanation
    finally:
        if old_key is not None:
            os.environ["GROQ_API_KEY"] = old_key

def test_scenario_6_missing_incident_record(db_session):
    """
    Test 6: Missing incident record
    - Open an older trace that has spans but no stored incident record.
    - Expected: Dynamic evaluation or the appropriate non-incident performance insight is displayed.
    """
    # 6a. Legacy trace that is healthy (no stored incident)
    legacy_healthy_id = "trace-legacy-healthy"
    db_session.add(Span(span_id="lh1", trace_id=legacy_healthy_id, service_name="auth", operation_name="login", duration_ms=30.0, status="OK"))
    db_session.add(Span(span_id="lh2", trace_id=legacy_healthy_id, service_name="db", operation_name="query", duration_ms=50.0, status="OK"))
    db_session.commit()

    res_healthy = get_incident_detail(legacy_healthy_id, db_session)
    assert res_healthy["incident"] is False
    assert res_healthy["performance_insight"] is not None
    assert res_healthy["performance_insight"]["service_name"] == "db"
    assert res_healthy["performance_insight"]["operation_name"] == "query"

    # 6b. Legacy trace that had an error but no incident was stored at ingest
    legacy_error_id = "trace-legacy-error"
    db_session.add(Span(span_id="le1", trace_id=legacy_error_id, service_name="web", operation_name="index", duration_ms=100.0, status="OK"))
    db_session.add(Span(span_id="le2", trace_id=legacy_error_id, service_name="backend", operation_name="rpc", duration_ms=80.0, status="ERROR", attributes={"error": "rpc_error"}))
    db_session.commit()

    res_error = get_incident_detail(legacy_error_id, db_session)
    assert res_error["incident"] is True
    assert res_error["root_cause"]["service_name"] == "backend"
    assert res_error["evidence"]["status"] == "ERROR"

def test_scenario_7_screenshot_trace(db_session):
    """
    Test 7: Existing screenshot trace
    - Test req-banking-713695 exact span data:
      Total duration: 290 ms
      verify_token in auth-service: 45 ms
      transfer_funds in ledger-service: 185 ms (63.8%)
      send_sms in notification-service: 60 ms
    - Expected: The new non-incident performance insight is visible, incident is False.
    """
    trace_id = "req-banking-713695"
    payload = IngestRequest(spans=[
        SpanInput(span_id="span-1", trace_id=trace_id, parent_id=None, service_name="auth-service", operation_name="verify_token", duration_ms=45.0, status="OK"),
        SpanInput(span_id="span-2", trace_id=trace_id, parent_id="span-1", service_name="ledger-service", operation_name="transfer_funds", duration_ms=185.0, status="OK"),
        SpanInput(span_id="span-3", trace_id=trace_id, parent_id="span-1", service_name="notification-service", operation_name="send_sms", duration_ms=60.0, status="OK"),
    ])
    ingest_spans(payload, db_session)

    res = get_incident_detail(trace_id, db_session)
    assert res["trace_id"] == "req-banking-713695"
    assert res["incident"] is False
    assert res["performance_insight"] is not None

    insight = res["performance_insight"]
    assert insight["service_name"] == "ledger-service"
    assert insight["operation_name"] == "transfer_funds"
    assert insight["duration_ms"] == 185.0
    assert insight["latency_percentage"] == 63.8
    assert insight["status"] == "OK"
    assert "'transfer_funds' in 'ledger-service' contributed the most latency, accounting for approximately 63.8% of the total trace duration. However, the trace did not meet the configured incident detection thresholds." in insight["explanation"]

    # Also verify that /incidents does NOT list this healthy trace as an incident
    all_incidents = get_all_incidents(db_session)
    assert not any(inc["trace_id"] == trace_id for inc in all_incidents)

