def parse_spans(spans):
    """
    Takes a list of Span DB objects and returns
    a clean structured dict for the LLM to summarize
    """
    from backend.services.classification import value
    parsed = []
    for span in spans:
        parsed.append({
            "service": value(span, "service_name"),
            "operation": value(span, "operation_name"),
            "duration_ms": value(span, "duration_ms"),
            "status": value(span, "status"),
            "parent_id": value(span, "parent_id"),
            "attributes": value(span, "attributes") or {}
        })

    # Sort by duration descending to highlight slowest spans
    parsed.sort(key=lambda x: x["duration_ms"], reverse=True)

    has_error = any(s["status"] == "ERROR" for s in parsed)
    total_duration = sum(s["duration_ms"] for s in parsed)
    services_involved = sorted(set(s["service"] for s in parsed))
    error_spans = [s for s in parsed if s["status"] == "ERROR"]

    return {
        "spans": parsed,
        "has_error": has_error,
        "total_duration_ms": total_duration,
        "services_involved": services_involved,
        "error_spans": error_spans
    }
