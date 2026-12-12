from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.models import Span, TraceSummary, TraceProcessing
from backend.services.summarizer import generate_summary, generate_comparison
from backend.services import cache
from backend.services.numeric import validated_total
from pydantic import BaseModel
import logging
logger = logging.getLogger(__name__)

router = APIRouter()

@router.get("/summary/{trace_id}")
def get_summary(trace_id: str, db: Session = Depends(get_db)):
    try:
        state = db.get(TraceProcessing, trace_id)
        if state and (state.is_partial or state.analysis_revision < state.data_revision):
            return {"trace_id": trace_id, "summary": None, "pending": True}
        key = cache.summary_key(state)
        cached = cache.get(key)
        if cached:
            return cached
        existing = db.query(TraceSummary).filter(TraceSummary.trace_id == trace_id).first()
        if existing:
            result = {"trace_id": trace_id, "summary": existing.summary, "source": state.summary_source if state else None}
            cache.put(key, result)
            return result

        spans = db.query(Span).filter(Span.trace_id == trace_id).all()
        if not spans:
            return {"error": "Trace not found"}

        # Lazy legacy reads must not introduce a second, unfenced summary writer.
        validated_total(spans)
        from backend.services.regeneration import schedule_regeneration
        from backend.services.summarizer import generate_fallback_summary
        schedule_regeneration(db, trace_id)
        return {"trace_id": trace_id, "summary": generate_fallback_summary(spans),
                "source": "fallback", "pending": True}
    except Exception as e:
        logger.error("get_summary failed type=%s", type(e).__name__)
        return {"error": "Failed to retrieve or generate trace summary"}


@router.post("/summary/{trace_id}/regenerate")
def regenerate_summary(trace_id: str, db: Session = Depends(get_db)):
    from backend.services.regeneration import schedule_regeneration
    return schedule_regeneration(db, trace_id)


class CompareRequest(BaseModel):
    trace_id_a: str
    trace_id_b: str

@router.post("/compare")
def compare_traces(payload: CompareRequest, db: Session = Depends(get_db)):
    try:
        for trace_id in (payload.trace_id_a, payload.trace_id_b):
            state = db.get(TraceProcessing, trace_id)
            if state and (state.is_partial or state.data_revision != state.analysis_revision):
                return {"pending": True, "comparison": "Trace analysis is still processing"}
        spans_a = db.query(Span).filter(Span.trace_id == payload.trace_id_a).all()
        spans_b = db.query(Span).filter(Span.trace_id == payload.trace_id_b).all()

        if not spans_a or not spans_b:
            return {"error": "One or both traces not found"}

        validated_total(spans_a)
        validated_total(spans_b)

        summary_a = db.query(TraceSummary).filter(TraceSummary.trace_id == payload.trace_id_a).first()
        summary_b = db.query(TraceSummary).filter(TraceSummary.trace_id == payload.trace_id_b).first()

        text_a = summary_a.summary if summary_a else generate_summary(spans_a)
        text_b = summary_b.summary if summary_b else generate_summary(spans_b)

        cat_a = spans_a[0].category if spans_a else "general"
        cat_b = spans_b[0].category if spans_b else "general"

        comparison = generate_comparison(spans_a, spans_b, text_a, text_b, cat_a, cat_b)

        return {
            "trace_id_a": payload.trace_id_a,
            "trace_id_b": payload.trace_id_b,
            "summary_a": text_a,
            "summary_b": text_b,
            "comparison": comparison
        }
    except Exception as e:
        logger.error("compare_traces failed type=%s", type(e).__name__)
        return {"error": "Failed to compare traces"}
