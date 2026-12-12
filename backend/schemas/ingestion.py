import json
from typing import Any
from pydantic import BaseModel, Field, field_validator, model_validator
from backend.config import MAX_BATCH_SPANS, MAX_ATTRIBUTE_BYTES, MAX_PAYLOAD_BYTES, MAX_SPAN_DURATION_MS


class SpanInput(BaseModel):
    span_id: str = Field(min_length=1, max_length=256)
    trace_id: str = Field(min_length=1, max_length=256)
    parent_id: str | None = Field(default=None, max_length=256)
    service_name: str = Field(min_length=1, max_length=512)
    operation_name: str = Field(min_length=1, max_length=1024)
    duration_ms: float = Field(ge=0, le=MAX_SPAN_DURATION_MS, allow_inf_nan=False)
    status: str
    attributes: dict[str, Any] | None = Field(default_factory=dict)
    category: str | None = Field(default="general", max_length=128)

    @field_validator("status")
    @classmethod
    def validate_status(cls, value):
        value = value.upper()
        if value not in {"OK", "ERROR", "UNSET"}:
            raise ValueError("status must be one of 'OK', 'ERROR', 'UNSET'")
        return value

    @field_validator("span_id", "trace_id", "service_name", "operation_name")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("must not be blank")
        return value

    @field_validator("attributes")
    @classmethod
    def bounded_attributes(cls, value):
        if len(json.dumps(value, allow_nan=False).encode()) > MAX_ATTRIBUTE_BYTES:
            raise ValueError("span attributes exceed configured limit")
        return value


class IngestRequest(BaseModel):
    spans: list[SpanInput] = Field(min_length=1, max_length=MAX_BATCH_SPANS)
    completed_trace_ids: list[str] = Field(default_factory=list, max_length=MAX_BATCH_SPANS)

    @model_validator(mode="after")
    def validate_graph(self):
        if len(self.model_dump_json().encode()) > MAX_PAYLOAD_BYTES:
            raise ValueError("payload exceeds configured limit")
        by_id = {s.span_id: s for s in self.spans}
        if not set(self.completed_trace_ids).issubset({s.trace_id for s in self.spans}):
            raise ValueError("completion signals must reference submitted traces")
        for span in self.spans:
            seen, parent = {span.span_id}, span.parent_id
            while parent in by_id:
                if parent in seen:
                    raise ValueError("parent-child cycle detected")
                seen.add(parent)
                ancestor = by_id[parent]
                if ancestor.trace_id != span.trace_id:
                    raise ValueError("parent belongs to a different trace")
                parent = ancestor.parent_id
        return self
