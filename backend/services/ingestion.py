"""Shared durable acceptance for legacy and asynchronous ingestion."""
from collections import defaultdict
from uuid import uuid4
from fastapi import HTTPException
from backend.models import Span, IngestionRequest, IngestionTrace, TraceProcessing
from backend.messaging.outbox import digest, enqueue, insert_once, utcnow
from backend.services.classification import rule_category
from backend.services.numeric import validated_total


def normalized(span):
    data = span.model_dump() if hasattr(span, "model_dump") else dict(span)
    data["attributes"] = data.get("attributes") or {}
    data["category"] = data.get("category") or "general"
    return data


def accept(payload, db, idempotency_key=None, legacy=False, paste=False):
    unique = {}
    for span in payload.spans:
        item = normalized(span)
        if item["span_id"] in unique and unique[item["span_id"]] != item:
            raise HTTPException(409, "Conflicting duplicate span ID within request")
        unique[item["span_id"]] = item
    canonical = {"spans": sorted(unique.values(), key=lambda s: s["span_id"]),
                 "completed_trace_ids": sorted(set(payload.completed_trace_ids))}
    payload_hash = digest(canonical)
    request_id, now = str(uuid4()), utcnow()
    groups = defaultdict(list)
    for span in unique.values():
        groups[span["trace_id"]].append(span)
    try:
        if db.get_bind().dialect.name == "postgresql":
            # Serialize parent identity creation/reference across otherwise disjoint traces.
            from sqlalchemy import text
            identities = {s["span_id"] for s in unique.values()} | {s["parent_id"] for s in unique.values() if s["parent_id"]}
            for identity in sorted(identities):
                key = int(digest(identity)[:16], 16)
                db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": key if key < 2**63 else key - 2**64})
        inserted = insert_once(db, IngestionRequest, dict(ingestion_id=request_id,
            idempotency_key=idempotency_key, payload_hash=payload_hash, trace_ids=sorted(groups),
            accepted_at=now, status="ACCEPTED"), ["idempotency_key"])
        if not inserted:
            existing = db.query(IngestionRequest).filter_by(idempotency_key=idempotency_key).one()
            if existing.payload_hash != payload_hash:
                raise HTTPException(409, "Idempotency-Key was already used with a different payload")
            db.commit()
            return existing
        # Sorted acquisition avoids deadlocks for overlapping multi-trace batches.
        for trace_id in sorted(groups):
            spans = groups[trace_id]
            insert_once(db, TraceProcessing, dict(trace_id=trace_id, assembly_started_at=now,
                last_span_at=now, data_revision=0, analysis_revision=0), ["trace_id"])
            state = db.query(TraceProcessing).filter_by(trace_id=trace_id).with_for_update().one()
            existing_spans = db.query(Span).filter_by(trace_id=trace_id).all()
            existing_ids = {s.span_id for s in existing_spans}
            try:
                validated_total(existing_spans + [s for s in spans if s["span_id"] not in existing_ids])
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            explicit_categories = {candidate for span in spans for candidate in (span["category"], span["attributes"].get("category"))
                                   if isinstance(candidate, str) and candidate.strip() and candidate not in {"general", "custom"}}
            if state.category_override:
                explicit_categories.add(state.category_override)
            if len(explicit_categories) > 1:
                raise HTTPException(409, "Conflicting explicit categories for one trace")
            if explicit_categories:
                state.category_override = next(iter(explicit_categories))
            category, _ = rule_category(spans, honor_explicit=not paste)
            classification = None
            if legacy:
                explicit = any(isinstance(candidate, str) and candidate.strip() and candidate not in {"general", "custom"}
                               for span in spans for candidate in (span["category"], span["attributes"].get("category")))
                if paste or not explicit:
                    from backend.services.summarizer import classification_result
                    classification = classification_result(spans)
                    category = classification.output
                    if classification.success and not state.category_override:
                        state.category_override = category
            added = False
            for item in sorted(spans, key=lambda s: s["span_id"]):
                content_hash = digest(item)
                values = dict(item, category=category, payload_hash=content_hash)
                if insert_once(db, Span, values, ["span_id"]):
                    added = True
                else:
                    stored = db.get(Span, item["span_id"])
                    same = stored.payload_hash == content_hash
                    if stored.payload_hash is None:
                        old = {key: getattr(stored, key) for key in item}
                        # Pre-upgrade derived categories cannot reconstruct an unspecified category.
                        if item["category"] in {"general", "custom"}:
                            old["category"] = item["category"]
                        old["attributes"] = old["attributes"] or {}
                        same = digest(old) == content_hash
                    if not same:
                        raise HTTPException(409, "Span ID already exists with conflicting content")
            from backend.services.trace_assembly import validate_relationships
            validate_relationships(db, trace_id)
            completed = legacy or trace_id in payload.completed_trace_ids
            changed_revision = added or state.data_revision == 0
            newly_complete = completed and not state.explicit_complete
            if changed_revision:
                if state.is_partial is False:
                    state.assembly_started_at = now
                state.data_revision += 1
                state.enrichment_generation = 0
                state.category_source = "groq" if classification and classification.success else "fallback"
                state.category_recommendation = category if classification and classification.success else None
                state.analysis_outcome = state.performance_insight = state.root_candidate = None
                state.summary_source = state.explanation_source = None
                state.last_span_at = now
                state.explicit_complete = completed
                state.is_partial = not completed
                state.ingestion_state, state.rca_state = "ACCEPTED", "PENDING"
                state.summary_state = state.explanation_state = state.enrichment_state = "PENDING"
                state.failed_stage = state.error_message = None
                state.retry_count = 0
                state.ingestion_id = request_id
            elif completed:
                state.explicit_complete = True
            db.flush()
            db.add(IngestionTrace(ingestion_id=request_id, trace_id=trace_id, target_revision=state.data_revision))
            if changed_revision:
                enqueue(db, "ingestion", trace_id, state.data_revision)
            elif newly_complete and state.analysis_revision < state.data_revision:
                # A new immutable wake-up event avoids locking an existing event while
                # holding the trace lock (workers acquire those locks in the opposite order).
                enqueue(db, "ingestion", trace_id, state.data_revision, discriminator="complete")
        from backend.services.processing import refresh_requests
        db.flush()
        refresh_requests(db, sorted(groups))
        db.commit()
        return db.get(IngestionRequest, request_id)
    except Exception:
        db.rollback()
        raise
