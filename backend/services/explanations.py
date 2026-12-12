from backend.services.llm import complete


def fallback_explanation(root_cause):
    if root_cause["status"] == "ERROR":
        err_msg = root_cause["attributes"].get("error") or root_cause["attributes"].get("exception") or "an execution error"
        return f"The operation '{root_cause['operation_name']}' in service '{root_cause['service_name']}' is the most likely root cause. It failed with error '{err_msg}' and consumed approximately {root_cause['latency_percentage']}% of the total trace duration."
    return f"The operation '{root_cause['operation_name']}' in service '{root_cause['service_name']}' is the primary latency bottleneck, consuming approximately {root_cause['latency_percentage']}% of the total request duration ({root_cause['duration_ms']:.1f} ms)."


def explanation_result(root_cause, total_duration, has_error):
    # Deliberately omit raw attributes from provider input.
    evidence = {k: v for k, v in root_cause.items() if k != "attributes"}
    return complete(
        f"Explain the likely root cause in 1-2 plain English sentences. Evidence: {evidence}. "
        f"Summed span duration: {total_duration}ms. Has errors: {has_error}. "
        "Do not invent causes or use markup.", fallback_explanation(root_cause), max_tokens=150,
    )
