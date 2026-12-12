import json
from unittest.mock import patch, MagicMock
import pytest
from tracestory_sdk import TraceStory


def test_async_submission_and_status():
    client = TraceStory("http://localhost:8000", timeout=3)
    with patch("urllib.request.urlopen") as urlopen:
        response = MagicMock()
        response.read.return_value = b'{"ingestion_id":"i","status":"ACCEPTED"}'
        urlopen.return_value.__enter__.return_value = response
        spans = [dict(span_id="s", trace_id="t", service_name="svc", operation_name="op", duration_ms=1, status="OK")]
        assert client.submit_trace(spans, "stable-key", ["t"])["ingestion_id"] == "i"
        request = urlopen.call_args.args[0]
        assert request.full_url.endswith("/api/v2/ingest")
        assert request.get_header("Idempotency-key") == "stable-key"
        assert json.loads(request.data)["completed_trace_ids"] == ["t"]
        assert urlopen.call_args.kwargs["timeout"] == 3
        client.get_processing("trace name")
        assert urlopen.call_args.args[0].full_url.endswith("/trace%20name/processing")


def test_bounded_sdk_polling():
    client = TraceStory("http://localhost:8000")
    with patch.object(client, "get_ingestion", return_value={"status": "COMPLETED"}) as get:
        assert client.wait_for_ingestion("i")["status"] == "COMPLETED"
        assert get.call_count == 1
    with patch.object(client, "get_ingestion", return_value={"status": "PROCESSING"}):
        with pytest.raises(TimeoutError):
            client.wait_for_ingestion("i", timeout=0.01, interval=0.001)
    with pytest.raises(ValueError):
        client.wait_for_ingestion("i", interval=0)


def test_sdk_authentication_is_explicit_and_backward_compatible():
    client = TraceStory("http://localhost:8000", api_key="test-only-sdk-credential")
    with patch("urllib.request.urlopen") as urlopen:
        response = MagicMock(); response.read.return_value = b'{"status":"COMPLETED"}'
        urlopen.return_value.__enter__.return_value = response
        client.get_processing("t")
        assert urlopen.call_args.args[0].get_header("Authorization") == "Bearer test-only-sdk-credential"
        assert urlopen.call_args.kwargs["timeout"] == 30
