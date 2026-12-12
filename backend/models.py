from sqlalchemy import Column, String, Float, Text, DateTime, JSON, Integer, Boolean, ForeignKey, Index
from sqlalchemy.sql import func
from backend.database import Base

class Span(Base):
    __tablename__ = "spans"

    span_id = Column(String, primary_key=True)
    trace_id = Column(String, nullable=False, index=True)
    parent_id = Column(String, nullable=True, index=True)
    service_name = Column(String, nullable=False)
    operation_name = Column(String, nullable=False)
    duration_ms = Column(Float, nullable=False)
    status = Column(String, nullable=False)
    attributes = Column(JSON, nullable=True)
    category = Column(String, nullable=True, default="general")
    payload_hash = Column(String(64), nullable=True)
    created_at = Column(DateTime, default=func.now())


class TraceSummary(Base):
    __tablename__ = "trace_summaries"

    trace_id = Column(String, primary_key=True)
    summary = Column(Text, nullable=False)
    root_service = Column(String, nullable=True)
    total_duration_ms = Column(Float, nullable=True)
    has_error = Column(String, nullable=True)
    category = Column(String, nullable=True, default="general")
    created_at = Column(DateTime, default=func.now())


class Incident(Base):
    __tablename__ = "incidents"

    trace_id = Column(String, primary_key=True)
    severity = Column(String, nullable=False)
    title = Column(String, nullable=False)
    root_cause_span_id = Column(String, nullable=False)
    root_cause_service = Column(String, nullable=False)
    root_cause_operation = Column(String, nullable=False)
    reason = Column(String, nullable=False)
    duration_ms = Column(Float, nullable=False)
    status = Column(String, nullable=False)
    latency_percentage = Column(Float, nullable=False)
    explanation = Column(Text, nullable=True)
    analysis_revision = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=func.now())


class IngestionRequest(Base):
    __tablename__ = "ingestion_requests"
    ingestion_id = Column(String, primary_key=True)
    idempotency_key = Column(String(256), unique=True, nullable=True)
    payload_hash = Column(String(64), nullable=False)
    status = Column(String, nullable=False, default="ACCEPTED", index=True)
    trace_ids = Column(JSON, nullable=False)
    accepted_at = Column(DateTime, nullable=False)
    completed_at = Column(DateTime)
    error_message = Column(Text)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())


class TraceProcessing(Base):
    __tablename__ = "trace_processing"
    trace_id = Column(String, primary_key=True)
    ingestion_id = Column(String, ForeignKey("ingestion_requests.ingestion_id"))
    data_revision = Column(Integer, nullable=False, default=0)
    analysis_revision = Column(Integer, nullable=False, default=0)
    enrichment_generation = Column(Integer, nullable=False, default=0)
    enrichment_revision = Column(Integer, nullable=False, default=0)
    enrichment_completed_generation = Column(Integer, nullable=False, default=-1)
    category_override = Column(String)
    ingestion_state = Column(String, nullable=False, default="ACCEPTED")
    rca_state = Column(String, nullable=False, default="PENDING")
    summary_state = Column(String, nullable=False, default="PENDING")
    explanation_state = Column(String, nullable=False, default="PENDING")
    enrichment_state = Column(String, nullable=False, default="PENDING")
    analysis_outcome = Column(String)
    explanation_source = Column(String)
    summary_source = Column(String)
    category_source = Column(String, default="fallback")
    category_recommendation = Column(String)
    failed_stage = Column(String)
    error_message = Column(Text)
    retry_count = Column(Integer, nullable=False, default=0)
    performance_insight = Column(JSON)
    root_candidate = Column(JSON)
    is_partial = Column(Boolean, nullable=False, default=True)
    explicit_complete = Column(Boolean, nullable=False, default=False)
    assembly_started_at = Column(DateTime, nullable=False)
    last_span_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())


class IngestionTrace(Base):
    __tablename__ = "ingestion_traces"
    ingestion_id = Column(String, ForeignKey("ingestion_requests.ingestion_id"), primary_key=True)
    trace_id = Column(String, ForeignKey("trace_processing.trace_id"), primary_key=True, index=True)
    target_revision = Column(Integer, nullable=False)


class OutboxEvent(Base):
    __tablename__ = "outbox_events"
    __table_args__ = (Index("ix_outbox_due", "status", "next_attempt_at"),)
    event_id = Column(String, primary_key=True)
    event_type = Column(String, nullable=False)
    aggregate_id = Column(String, nullable=False, index=True)
    payload = Column(JSON, nullable=False)
    status = Column(String, nullable=False, default="PENDING", index=True)
    attempts = Column(Integer, nullable=False, default=0)
    execution_attempts = Column(Integer, nullable=False, default=0)
    execution_starts = Column(Integer, nullable=False, default=0)
    execution_failures = Column(Integer, nullable=False, default=0)
    delivery_recoveries = Column(Integer, nullable=False, default=0)
    last_started_at = Column(DateTime)
    checkpoint = Column(JSON)
    next_attempt_at = Column(DateTime, nullable=False, index=True)
    claimed_until = Column(DateTime)
    claim_token = Column(String)
    execution_until = Column(DateTime)
    execution_token = Column(String)
    last_error = Column(Text)
    created_at = Column(DateTime, default=func.now())
    delivered_at = Column(DateTime)
    processed_at = Column(DateTime)


class AccessBudget(Base):
    __tablename__ = "access_budgets"
    principal = Column(String, primary_key=True)
    window_started_at = Column(DateTime, nullable=False)
    requests = Column(Integer, nullable=False, default=0)


class RequestLease(Base):
    __tablename__ = "request_leases"
    lease_id = Column(String, primary_key=True)
    principal = Column(String, nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False, index=True)
