from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.models import Incident, Span, TraceProcessing
from backend.services.processing import serialize
from backend.services.incidents import incident_view
from backend.services.numeric import validated_total, json_safe

router = APIRouter()

@router.get("/incidents")
def get_all_incidents(db: Session = Depends(get_db)):
    """
    Returns all cached incidents in the database.
    """
    incidents = db.query(Incident).order_by(Incident.created_at.desc()).all()
    result = []
    for inc in incidents:
        state = db.get(TraceProcessing, inc.trace_id)
        result.append(incident_view(inc, state))
    return result

@router.get("/incidents/{trace_id}")
def get_incident_detail(trace_id: str, db: Session = Depends(get_db)):
    """
    Returns incident RCA metadata for a specific trace_id.
    """
    state = db.get(TraceProcessing, trace_id)
    if state and (state.is_partial or state.analysis_revision < state.data_revision):
        old = db.get(Incident, trace_id)
        return {"trace_id": trace_id, "incident": False, "performance_insight": None, "pending": True,
                "historical_incident": incident_view(old, state) if old else None, "processing": serialize(state)}
    if state and state.analysis_outcome == "healthy":
        return {"trace_id": trace_id, "incident": False, "performance_insight": state.performance_insight,
                "explanation_source": state.explanation_source}
    incident = db.query(Incident).filter(Incident.trace_id == trace_id).first()
    if incident:
        return {
            "trace_id": incident.trace_id,
            "incident": True,
            "severity": incident.severity,
            "title": incident.title,
            "root_cause": {
                "service_name": incident.root_cause_service,
                "operation_name": incident.root_cause_operation,
                "span_id": incident.root_cause_span_id
            },
            "reason": incident.reason,
            "evidence": {
                "duration_ms": json_safe(incident.duration_ms),
                "status": incident.status,
                "latency_percentage": json_safe(incident.latency_percentage)
            },
            "explanation": incident.explanation
        }

    # Try dynamic evaluation fallback for legacy traces or non-incident traces
    spans = db.query(Span).filter(Span.trace_id == trace_id).all()
    if not spans:
        return {"trace_id": trace_id, "incident": False, "performance_insight": None, "error": "Trace not found"}

    from backend.services.rca import evaluate_incident, generate_performance_insight
    try:
        validated_total(spans)
    except ValueError:
        return {"trace_id": trace_id, "incident": False, "error": "Invalid stored duration; data correction required"}
    new_incident = evaluate_incident(trace_id, spans, db)
    if new_incident:
        return {
            "trace_id": new_incident.trace_id,
            "incident": True,
            "severity": new_incident.severity,
            "title": new_incident.title,
            "root_cause": {
                "service_name": new_incident.root_cause_service,
                "operation_name": new_incident.root_cause_operation,
                "span_id": new_incident.root_cause_span_id
            },
            "reason": new_incident.reason,
            "evidence": {
                "duration_ms": new_incident.duration_ms,
                "status": new_incident.status,
                "latency_percentage": new_incident.latency_percentage
            },
            "explanation": new_incident.explanation
        }

    total_duration = sum(s.duration_ms for s in spans)
    performance_insight = generate_performance_insight(spans, total_duration)

    return {
        "trace_id": trace_id,
        "incident": False,
        "performance_insight": performance_insight
    }
