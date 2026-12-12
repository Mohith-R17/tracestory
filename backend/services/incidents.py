"""Expose historical evidence explicitly instead of relabeling it as current analysis."""
from backend.services.processing import serialize
from backend.services.numeric import json_safe


def incident_view(incident, state):
    stale = state is not None and incident.analysis_revision != state.data_revision
    complete = state is not None and state.analysis_revision == state.data_revision and state.rca_state == "COMPLETED"
    return {
        "trace_id": incident.trace_id, "severity": incident.severity, "title": incident.title,
        "root_cause_service": incident.root_cause_service, "root_cause_operation": incident.root_cause_operation,
        "duration_ms": json_safe(incident.duration_ms), "created_at": incident.created_at,
        "analysis_revision": incident.analysis_revision, "stale": stale,
        "revision_known": state is not None,
        "current": complete and not stale,
        "evidence_status": "FAILED" if state and state.rca_state == "FAILED" else ("STALE" if stale else ("COMPLETED" if complete else "PENDING")),
        "processing": serialize(state) if state else None,
    }
