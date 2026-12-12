from datetime import timedelta
from backend.config import ASSEMBLY_IDLE_SECONDS, ASSEMBLY_MAX_SECONDS


def ready_at(state):
    if state.explicit_complete:
        return state.last_span_at
    return min(state.last_span_at + timedelta(seconds=ASSEMBLY_IDLE_SECONDS),
               state.assembly_started_at + timedelta(seconds=ASSEMBLY_MAX_SECONDS))


def validate_relationships(db, trace_id):
    """Linear graph walk; unknown parents remain valid for partial distributed traces."""
    from fastapi import HTTPException
    from backend.models import Span
    known = {s.span_id: s for s in db.query(Span).filter_by(trace_id=trace_id)}
    if known and db.query(Span.span_id).filter(Span.parent_id.in_(known), Span.trace_id != trace_id).first():
        raise HTTPException(422, "New parent is referenced by children in a different trace")
    missing = {s.parent_id for s in known.values() if s.parent_id and s.parent_id not in known}
    if missing and db.query(Span.span_id).filter(Span.span_id.in_(missing), Span.trace_id != trace_id).first():
        raise HTTPException(422, "Parent belongs to a different trace")
    verified = set()
    for start in known:
        node, path = start, set()
        while node in known and node not in verified:
            if node in path:
                raise HTTPException(422, "Parent-child cycle detected")
            path.add(node)
            node = known[node].parent_id
        verified.update(path)
