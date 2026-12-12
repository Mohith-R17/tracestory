"""Validate inputs without changing the original RCA arithmetic or scoring functions."""
import math
from backend.config import MAX_SPAN_DURATION_MS, MAX_TRACE_DURATION_MS


def validated_total(spans):
    values = [s.get("duration_ms") if isinstance(s, dict) else s.duration_ms for s in spans]
    if any(not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 or v > MAX_SPAN_DURATION_MS for v in values):
        raise ValueError("Span duration is outside the supported finite range")
    total = sum(values)
    if not math.isfinite(total) or total > MAX_TRACE_DURATION_MS:
        raise ValueError("Trace duration exceeds the supported finite aggregate limit")
    return total


def json_safe(value):
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [json_safe(v) for v in value]
    return value
