from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from backend.main import app
from backend.database import get_db
from backend.models import RequestLease
from backend.messaging.outbox import utcnow

KEY = "test-only-access-key-not-a-real-secret-123456"


@pytest.fixture
def client(db_session, monkeypatch):
    monkeypatch.setenv("TRACESTORY_LOCAL_MODE", "0")
    monkeypatch.setenv("TRACESTORY_API_KEYS", KEY)
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        with TestClient(app) as http:
            yield http
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/traces"), ("GET", "/api/traces/t"), ("GET", "/api/incidents"),
    ("GET", "/api/incidents/t"), ("GET", "/api/summary/t"), ("GET", "/api/traces/t/processing"),
    ("GET", "/api/ingestions/i"), ("POST", "/api/ingest"), ("POST", "/api/ingest/paste"),
    ("POST", "/api/v2/ingest"), ("POST", "/api/compare"), ("POST", "/api/summary/t/regenerate"),
])
def test_all_data_routes_require_credentials(client, method, path):
    assert client.request(method, path, json={}).status_code == 401
    assert client.request(method, path, json={}, headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_keys_rotate_and_data_is_accessible(client, monkeypatch):
    new = KEY + "-rotated"
    monkeypatch.setenv("TRACESTORY_API_KEYS", KEY + "," + new)
    for key in (KEY, new):
        assert client.get("/api/traces", headers={"Authorization": "Bearer " + key}).status_code == 200
    monkeypatch.setenv("TRACESTORY_API_KEYS", new)
    assert client.get("/api/traces", headers={"Authorization": "Bearer " + KEY}).status_code == 401
    assert client.get("/health").status_code == 200


def test_rate_limit_returns_retry_after(client, monkeypatch):
    monkeypatch.setenv("AUTH_RATE_LIMIT_PER_MINUTE", "2")
    headers = {"Authorization": "Bearer " + KEY}
    assert client.get("/api/traces", headers=headers).status_code == 200
    assert client.get("/api/traces", headers=headers).status_code == 200
    response = client.get("/api/traces", headers=headers)
    assert response.status_code == 429 and int(response.headers["Retry-After"]) >= 1


def test_concurrency_admission_is_shared_and_expiring(client, db_session, monkeypatch):
    monkeypatch.setenv("AUTH_MAX_CONCURRENT_REQUESTS", "1")
    db_session.add(RequestLease(lease_id="another-api-process", principal="workspace", expires_at=utcnow() + timedelta(minutes=1)))
    db_session.commit()
    headers = {"Authorization": "Bearer " + KEY}
    assert client.get("/api/traces", headers=headers).status_code == 429
    db_session.get(RequestLease, "another-api-process").expires_at = utcnow() - timedelta(seconds=1)
    db_session.commit()
    assert client.get("/api/traces", headers=headers).status_code == 200


def test_overlapping_requests_share_a_real_database_admission_limit(db_session, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from fastapi import Depends, FastAPI
    from backend.security import AuthenticationMiddleware, protected
    monkeypatch.setenv("TRACESTORY_LOCAL_MODE", "0")
    monkeypatch.setenv("TRACESTORY_API_KEYS", KEY)
    monkeypatch.setenv("AUTH_MAX_CONCURRENT_REQUESTS", "1")
    started, release = Event(), Event()
    factory = db_session.info["test_factory"]
    probe = FastAPI()
    probe.add_middleware(AuthenticationMiddleware)
    def isolated():
        with factory() as session:
            yield session
    probe.dependency_overrides[get_db] = isolated
    @probe.get("/api/probe", dependencies=[Depends(protected)])
    def blocked():
        started.set()
        assert release.wait(10)
        return {"ok": True}
    headers = {"Authorization": "Bearer " + KEY}
    def request():
        with TestClient(probe) as http:
            return http.get("/api/probe", headers=headers)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(request)
        try:
            assert started.wait(5)
            second = pool.submit(request).result(timeout=5)
            assert second.status_code == 429
        finally:
            release.set()
        assert first.result(timeout=5).status_code == 200
    assert request().status_code == 200  # completed request releases its admission lease


def test_ready_requires_migration_head_but_not_redis(client, monkeypatch):
    monkeypatch.setenv("CELERY_BROKER_URL", "redis://127.0.0.1:1/0")
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json()["checks"]["schema"] == "ok"


def test_missing_schema_is_live_but_not_ready(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACESTORY_LOCAL_MODE", "0")
    monkeypatch.setenv("TRACESTORY_API_KEYS", KEY)
    engine = create_engine("sqlite:///" + (tmp_path / "missing-schema-test.db").as_posix(), connect_args={"check_same_thread": False})
    factory = sessionmaker(bind=engine)
    def isolated():
        with factory() as db:
            yield db
    app.dependency_overrides[get_db] = isolated
    try:
        with TestClient(app) as http:
            assert http.get("/health").status_code == 200
            assert http.get("/ready").status_code == 503
            assert http.get("/ready").json()["checks"]["schema"] == "missing_migrations"
    finally:
        app.dependency_overrides.clear(); engine.dispose()
