"""Transactional deterministic analysis. No provider calls occur in this module."""
from sqlalchemy import func
from backend.models import Incident, Span, TraceSummary, TraceProcessing, IngestionRequest, IngestionTrace
from backend.messaging.outbox import enqueue, utcnow
from backend.services.rca import detect_incident, calculate_rca, calculate_severity, generate_performance_insight
from backend.services.explanations import fallback_explanation
from backend.services.summarizer import generate_fallback_summary
from backend.services.numeric import validated_total
from backend.services.classification import rule_category


def refresh_requests(db, trace_id):
    trace_ids = [trace_id] if isinstance(trace_id, str) else trace_id
    ids = [row[0] for row in db.query(IngestionTrace.ingestion_id).join(IngestionRequest,
        IngestionRequest.ingestion_id == IngestionTrace.ingestion_id).filter(IngestionTrace.trace_id.in_(trace_ids),
        IngestionRequest.status != "COMPLETED").distinct()]
    db.flush()
    for request in db.query(IngestionRequest).filter(IngestionRequest.ingestion_id.in_(ids)).order_by(IngestionRequest.ingestion_id).with_for_update():
        pairs = db.query(IngestionTrace, TraceProcessing).join(TraceProcessing, IngestionTrace.trace_id == TraceProcessing.trace_id).filter(IngestionTrace.ingestion_id == request.ingestion_id).populate_existing().all()
        if any(s.ingestion_state == "FAILED" and s.analysis_revision < link.target_revision for link, s in pairs):
            request.status, request.error_message = "FAILED", "Trace processing failed; inspect per-trace status"
            request.completed_at = utcnow()
        elif all(s.analysis_revision >= link.target_revision for link, s in pairs):
            if request.status != "COMPLETED":
                request.completed_at = utcnow()
            request.status, request.error_message = "COMPLETED", None
        else:
            request.status = "PROCESSING" if any(s.ingestion_state != "ACCEPTED" for _, s in pairs) else "ACCEPTED"
            request.completed_at = request.error_message = None


def analyze(db, state):
    spans = db.query(Span).filter_by(trace_id=state.trace_id).order_by(Span.created_at, Span.span_id).all()
    if not spans:
        raise ValueError("Trace contains no persisted spans")
    total = validated_total(spans)
    category = state.category_override or rule_category(spans, honor_explicit=False)[0]
    for span in spans:
        span.category = category
    summary = db.get(TraceSummary, state.trace_id)
    if summary is None:
        summary = TraceSummary(trace_id=state.trace_id)
        db.add(summary)
    summary.summary = generate_fallback_summary(spans)
    root = next((s for s in spans if not s.parent_id), spans[0])
    summary.root_service, summary.total_duration_ms = root.service_name, total
    summary.has_error = str(any(s.status == "ERROR" for s in spans))
    summary.category = category
    db.flush()
    # Retain the existing baseline definition, including this trace's summary.
    average = db.query(func.avg(TraceSummary.total_duration_ms)).filter_by(category=category).scalar() or 0.0
    detected, title, reason = detect_incident(spans, total, float(average))
    candidate, _ = calculate_rca(spans, total)
    state.root_candidate = candidate
    state.performance_insight = None if detected else generate_performance_insight(spans, total)
    incident = db.get(Incident, state.trace_id)
    if detected:
        if incident is None:
            incident = Incident(trace_id=state.trace_id)
            db.add(incident)
        incident.severity = calculate_severity(sum(s.status == "ERROR" for s in spans), candidate["latency_percentage"] / 100, total, float(average))
        incident.title, incident.reason = title, reason
        incident.root_cause_span_id = candidate["span_id"]
        incident.root_cause_service = candidate["service_name"]
        incident.root_cause_operation = candidate["operation_name"]
        incident.duration_ms, incident.status = candidate["duration_ms"], candidate["status"]
        incident.latency_percentage = candidate["latency_percentage"]
        incident.explanation = fallback_explanation(candidate)
        incident.analysis_revision = state.data_revision
    elif incident is not None:
        db.delete(incident)
    state.analysis_revision = state.data_revision
    state.analysis_outcome = "incident" if detected else "healthy"
    state.ingestion_state = state.rca_state = state.summary_state = state.explanation_state = "COMPLETED"
    state.summary_source = state.explanation_source = "fallback"
    state.is_partial = False
    state.failed_stage = state.error_message = None
    state.updated_at = utcnow()
    enqueue(db, "explanation", state.trace_id, state.data_revision, extra={"generation": state.enrichment_generation})
    db.flush()
    refresh_requests(db, state.trace_id)


def serialize(state):
    keys = ["trace_id", "ingestion_id", "data_revision", "analysis_revision", "enrichment_generation", "ingestion_state", "rca_state",
            "summary_state", "explanation_state", "enrichment_state", "analysis_outcome", "explanation_source",
            "summary_source", "category_source", "category_recommendation", "failed_stage", "error_message",
            "retry_count", "is_partial", "created_at", "updated_at"]
    result = {key: getattr(state, key) for key in keys}
    if state.ingestion_state == "FAILED" or state.rca_state == "FAILED":
        result["status"] = "FAILED"
    elif state.is_partial or state.analysis_revision < state.data_revision:
        result["status"] = "ACCEPTED" if state.ingestion_state == "ACCEPTED" else "PROCESSING"
    elif state.explanation_state == "COMPLETED" and state.summary_state == "COMPLETED":
        result["status"] = "EXPLANATION_COMPLETED"
    elif state.rca_state == "COMPLETED":
        result["status"] = "RCA_COMPLETED"
    else:
        result["status"] = "PROCESSING"
    return result
