"""Summaries, comparisons and classification with bounded optional Groq enrichment."""
import json
from backend.services.parser import parse_spans
from backend.services.classification import rule_category, value
from backend.services.llm import complete


def generate_fallback_summary(spans):
    """Computes a plain-English explanation fallback based on trace timeline metrics."""
    parsed = parse_spans(spans)
    services = ", ".join(parsed['services_involved'])
    total_ms = parsed['total_duration_ms']

    summary = f"The request involved services: {services} and took {total_ms:.1f} ms to complete. "

    if spans:
        # Sort spans by duration to find the slowest one
        slowest_span = max(
            spans,
            key=lambda s: (getattr(s, "duration_ms", 0) if not isinstance(s, dict) else s.get("duration_ms", 0)) or 0
        )
        if isinstance(slowest_span, dict):
            slowest_name = slowest_span.get("operation_name", "")
            slowest_svc = slowest_span.get("service_name", "")
            slowest_dur = slowest_span.get("duration_ms", 0)
        else:
            slowest_name = getattr(slowest_span, "operation_name", "")
            slowest_svc = getattr(slowest_span, "service_name", "")
            slowest_dur = getattr(slowest_span, "duration_ms", 0)

        summary += f"The operation '{slowest_name}' in service '{slowest_svc}' contributed the most latency, taking {slowest_dur:.1f} ms. "

    error_spans = [
        s for s in spans
        if (getattr(s, "status", "") if not isinstance(s, dict) else s.get("status", "")) == "ERROR"
    ]
    if error_spans:
        err_names = [
            (getattr(s, "operation_name", "") if not isinstance(s, dict) else s.get("operation_name", ""))
            for s in error_spans
        ]
        summary += f"The trace encountered errors in operations: {', '.join(err_names)}."
    else:
        summary += "No errors were encountered during the execution."

    return summary



def prompt_spans(spans):
    # No raw attributes or unbounded lists are sent to the provider.
    parsed = parse_spans(spans)
    parsed["spans"] = [{k: v for k, v in s.items() if k != "attributes"} for s in parsed["spans"][:30]]
    parsed["error_spans"] = [{k: v for k, v in s.items() if k != "attributes"} for s in parsed["error_spans"][:15]]
    return parsed


def summary_result(spans):
    fallback = generate_fallback_summary(spans)
    return complete("Write a 2-3 sentence plain English distributed trace summary. Mention slow services "
                    "and observed failures; do not invent facts. Data: " + json.dumps(prompt_spans(spans)), fallback)


def generate_summary(spans):
    return summary_result(spans).output


def generate_comparison(spans_a, spans_b, summary_a, summary_b, category_a="general", category_b="general"):
    dur_a = sum(value(s, "duration_ms", 0) for s in spans_a)
    dur_b = sum(value(s, "duration_ms", 0) for s in spans_b)
    diff = abs(dur_a - dur_b)
    faster, slower = ("Trace A", "Trace B") if dur_a < dur_b else ("Trace B", "Trace A")
    fallback = f"{faster} was faster than {slower} by {diff:.1f} ms. Trace A completed in {dur_a:.1f} ms, while Trace B took {dur_b:.1f} ms. Review the span breakdowns below to inspect visual execution block diffs."
    prompt = (f"Compare these distributed traces in 3-4 plain English sentences. Explain duration, errors, "
              f"services and priorities using observed facts. A category={category_a}: {prompt_spans(spans_a)} "
              f"B category={category_b}: {prompt_spans(spans_b)}. Summaries: {summary_a[:1500]} {summary_b[:1500]}")
    return complete(prompt, fallback, max_tokens=300).output


def classification_result(spans):
    fallback, _ = rule_category(spans, honor_explicit=False)
    names = [(value(s, "service_name"), value(s, "operation_name")) for s in spans[:40]]
    result = complete(f"Classify this trace into exactly one lowercase word: banking, food, retail, general. {names}",
                      fallback, max_tokens=10, temperature=0)
    if result.success and result.output.lower() not in {"banking", "food", "retail", "general"}:
        result.success, result.output, result.source = False, fallback, "fallback"
        result.error = "InvalidClassification"
    result.output = result.output.lower()
    return result


def classify_trace(spans):
    result = classification_result(spans)
    return result.output, 0.98 if result.success else rule_category(spans)[1]
