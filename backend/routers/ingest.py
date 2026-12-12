from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session
from backend.database import get_db
from backend.schemas.ingestion import SpanInput, IngestRequest
from backend.models import IngestionRequest as RequestRecord, TraceProcessing, Span
from backend.services.ingestion import accept
from backend.services.processing import serialize

router = APIRouter()


def accepted_response(record):
    return {"ingestion_id": record.ingestion_id, "trace_ids": record.trace_ids,
            "status": record.status, "status_url": f"/api/ingestions/{record.ingestion_id}"}


@router.post("/v2/ingest", status_code=202)
def ingest_async(payload: IngestRequest, db: Session = Depends(get_db),
                 idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=256)):
    if idempotency_key is not None and not idempotency_key.strip():
        raise HTTPException(422, "Idempotency-Key must not be blank")
    return accepted_response(accept(payload, db, idempotency_key))


def legacy_ingest(payload, db, paste=False):
    from backend.messaging.outbox import digest
    from backend.workers.ingestion_tasks import process_ingestion
    from sqlalchemy.orm import sessionmaker
    record = accept(payload, db, legacy=True, paste=paste)
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    # Compatibility path finishes processing before returning; v2 never executes workers here.
    for trace_id in record.trace_ids:
        db.expire_all()
        state = db.get(TraceProcessing, trace_id)
        revision = state.data_revision
        db.commit()
        process_ingestion(digest(["ingestion", trace_id, revision]), factory)
        # The compatibility response waits for RCA and usable fallbacks, never optional Groq.
        # Its enrichment intent is already committed in the outbox for the background worker.
    db.expire_all()
    category = db.query(Span).filter_by(trace_id=payload.spans[0].trace_id).first().category
    return category


@router.post("/ingest")
def ingest_spans(payload: IngestRequest, db: Session = Depends(get_db)):
    category = legacy_ingest(payload, db)
    return {"message": f"{len(payload.spans)} spans ingested successfully", "category": category}


@router.post("/ingest/paste")
def ingest_paste(payload: IngestRequest, db: Session = Depends(get_db)):
    category = legacy_ingest(payload, db, paste=True)
    return {"trace_id": payload.spans[0].trace_id, "message": f"{len(payload.spans)} spans ingested", "category": category}


@router.get("/ingestions/{ingestion_id}")
def ingestion_status(ingestion_id: str, db: Session = Depends(get_db)):
    record = db.get(RequestRecord, ingestion_id)
    if not record:
        raise HTTPException(404, "Ingestion request not found")
    from backend.models import IngestionTrace
    states = db.query(TraceProcessing).join(IngestionTrace, TraceProcessing.trace_id == IngestionTrace.trace_id).filter(IngestionTrace.ingestion_id == ingestion_id).all()
    return {**accepted_response(record), "accepted_at": record.accepted_at, "completed_at": record.completed_at,
            "error_message": record.error_message, "traces": [serialize(s) for s in states]}


@router.get("/traces/{trace_id}/processing")
def trace_processing(trace_id: str, db: Session = Depends(get_db)):
    state = db.get(TraceProcessing, trace_id)
    if not state:
        raise HTTPException(404, "Processing record not found")
    return serialize(state)
