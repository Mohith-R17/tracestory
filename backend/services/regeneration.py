"""Every regeneration is a durable, revision-aware request, including pre-upgrade traces."""
from uuid import uuid4
from fastapi import HTTPException
from backend.models import Span, TraceProcessing, TraceSummary, OutboxEvent
from backend.messaging.outbox import insert_once, enqueue, utcnow
from backend.services.numeric import validated_total


def schedule_regeneration(db, trace_id):
    spans = db.query(Span).filter_by(trace_id=trace_id).all()
    if not spans:
        return {"error": "Trace not found"}
    try:
        validated_total(spans)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    now = utcnow()
    # The upsert serializes adoption with concurrent v2 acceptance.
    insert_once(db, TraceProcessing, dict(trace_id=trace_id, assembly_started_at=now, last_span_at=now), ["trace_id"])
    state = db.query(TraceProcessing).filter_by(trace_id=trace_id).with_for_update().one()
    current = db.get(TraceSummary, trace_id)
    text = current.summary if current else None
    if state.data_revision == 0:
        state.data_revision = 1
        state.explicit_complete = True
        state.category_override = current.category if current and current.category not in {None, "general", "custom"} else None
        db.flush()
        enqueue(db, "ingestion", trace_id, state.data_revision)
    elif state.analysis_revision == state.data_revision:
        state.enrichment_generation += 1
        db.add(OutboxEvent(event_id=str(uuid4()), event_type="explanation", aggregate_id=trace_id,
            payload={"trace_id": trace_id, "revision": state.data_revision, "regenerate": True, "generation": state.enrichment_generation},
            status="PENDING", next_attempt_at=now))
        state.enrichment_state, state.updated_at = "PENDING", now
    db.commit()
    return {"trace_id": trace_id, "summary": text, "pending": True}
