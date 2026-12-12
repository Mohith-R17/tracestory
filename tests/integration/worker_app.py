"""Test-only worker fault injection; never imported by the production worker command."""
import os
from backend.workers.celery_app import celery_app
from backend.workers import ingestion_tasks, explanation_tasks

_analyze = ingestion_tasks.analyze


def analyze_with_process_failure(db, state):
    if state.trace_id.startswith("poison-"):
        os._exit(73)  # actual prefork child termination, after the durable execution claim
    return _analyze(db, state)


ingestion_tasks.analyze = analyze_with_process_failure
