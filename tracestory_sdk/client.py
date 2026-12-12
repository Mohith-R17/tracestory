import urllib.request
import urllib.error
import json
import time
import os
from uuid import uuid4
from urllib.parse import quote
from typing import List, Dict, Any

class TraceStoryError(Exception):
    """Custom exception raised when the TraceStory API returns an HTTP error."""
    def __init__(self, status_code: int, message: str):
        super().__init__(f"TraceStory API returned {status_code}: {message}")
        self.status_code = status_code
        self.message = message

class TraceStory:
    def __init__(self, base_url: str, timeout: float = 30.0, api_key: str | None = None):
        if not base_url:
            raise ValueError("base_url must be provided")
        # Strip trailing slash if present
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.timeout = timeout
        self.api_key = api_key if api_key is not None else os.getenv("TRACESTORY_API_KEY")
        self.base_url = base_url.rstrip("/")
        self.ingest_url = f"{self.base_url}/api/ingest"

    def send_trace(self, spans: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Sends a list of trace spans to the TraceStory HTTP API.

        Args:
            spans: List of span dictionaries. Each dictionary must contain:
                   trace_id, span_id, service_name, operation_name, duration_ms, status.

        Returns:
            Dict containing the API success response.

        Raises:
            TypeError: If input types are incorrect.
            ValueError: If inputs or spans lack required fields.
            TraceStoryError: If the server returns an HTTP error (4xx/5xx).
            ConnectionError: If connection to the API fails.
        """
        self._validate_spans(spans)
        return self._request(self.ingest_url, {"spans": spans})

    def submit_trace(self, spans, idempotency_key=None, completed_trace_ids=None):
        """Durably accept work; returning does not imply processing has finished."""
        self._validate_spans(spans)
        return self._request(f"{self.base_url}/api/v2/ingest",
            {"spans": spans, "completed_trace_ids": completed_trace_ids or []},
            {"Idempotency-Key": idempotency_key or str(uuid4())})

    def get_ingestion(self, ingestion_id, timeout=None):
        return self._request(f"{self.base_url}/api/ingestions/{quote(ingestion_id, safe='')}", timeout=timeout)

    def get_processing(self, trace_id):
        return self._request(f"{self.base_url}/api/traces/{quote(trace_id, safe='')}/processing")

    def wait_for_ingestion(self, ingestion_id, timeout=120, interval=1):
        """Bounded polling for deterministic processing; enrichment may continue afterward."""
        if timeout <= 0 or interval <= 0:
            raise ValueError("timeout and interval must be positive")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = self.get_ingestion(ingestion_id, timeout=min(self.timeout, max(0.001, deadline - time.monotonic())))
            if result["status"] in {"COMPLETED", "FAILED"}:
                return result
            remaining = deadline - time.monotonic()
            if remaining > 0:
                time.sleep(min(interval, remaining))
        raise TimeoutError("TraceStory processing did not finish before the polling deadline")

    @staticmethod
    def _validate_spans(spans):
        if not isinstance(spans, list):
            raise TypeError("spans must be a list of dictionaries")
        if not spans:
            raise ValueError("spans list cannot be empty")
        required = ["trace_id", "span_id", "service_name", "operation_name", "duration_ms", "status"]
        for index, span in enumerate(spans):
            if not isinstance(span, dict):
                raise TypeError(f"span at index {index} must be a dictionary")
            for field in required:
                if field not in span:
                    raise ValueError(f"span at index {index} is missing required field: {field}")

    def _request(self, url, payload=None, headers=None, timeout=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        access = {"Authorization": "Bearer " + self.api_key} if self.api_key else {}
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **access, **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout if timeout is None else timeout) as response:
                response_body = response.read().decode("utf-8")
                return json.loads(response_body)
        except urllib.error.HTTPError as e:
            message = ""
            try:
                error_body = e.read().decode("utf-8")
                error_json = json.loads(error_body)
                if "detail" in error_json:
                    detail = error_json["detail"]
                    if isinstance(detail, list):
                        msg_list = []
                        for item in detail:
                            if isinstance(item, dict):
                                loc = ".".join(str(x) for x in item.get("loc", []))
                                msg = item.get("msg", "Validation error")
                                msg_list.append(f"{loc}: {msg}")
                            else:
                                msg_list.append(str(item))
                        message = "; ".join(msg_list)
                    else:
                        message = str(detail)
                else:
                    message = error_body
            except Exception:
                message = e.reason or "Unknown Error"

            raise TraceStoryError(status_code=e.code, message=message) from e
        except Exception as e:
            raise ConnectionError(f"Failed to connect to TraceStory API ({type(e).__name__})") from e
