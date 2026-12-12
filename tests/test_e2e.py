"""HTTP-to-database workflow without subprocesses or application-data deletion."""
from fastapi.testclient import TestClient
from backend.main import app
from backend.database import get_db


def test_e2e(db_session):
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        with TestClient(app) as client:
            span = dict(span_id="e2e-s", trace_id="e2e-t", service_name="checkout",
                        operation_name="inventory", duration_ms=10, status="OK", category="retail")
            assert client.post("/api/ingest", json={"spans": [span]}).status_code == 200
            assert client.get("/api/traces/e2e-t").json()["spans"][0]["span_id"] == "e2e-s"
            assert client.get("/api/summary/e2e-t").json()["summary"]
            assert client.get("/api/incidents/e2e-t").json()["incident"] is False
    finally:
        app.dependency_overrides.clear()
