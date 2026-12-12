"""Real, task-owned PostgreSQL/Redis and Linux prefork subprocess workers only."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from types import SimpleNamespace
from urllib.parse import urlparse
from uuid import uuid4
import pytest
from redis import Redis
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from conftest import verified_test_postgres_url, migrate_test_engine


def wait_until(predicate, timeout=20):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        result = predicate()
        if result:
            return result
        time.sleep(0.1)
    raise AssertionError("Isolated distributed test condition did not become true")


@pytest.fixture
def distributed(tmp_path, monkeypatch):
    if os.name == "nt" or not os.getenv("TEST_REDIS_URL") or not os.getenv("TEST_POSTGRES_URL"):
        pytest.skip("Run the isolated Linux PostgreSQL/Redis integration Compose profile")
    from backend.workers.celery_app import celery_app
    from backend.workers import reconciliation, ownership
    url = verified_test_postgres_url(os.environ["TEST_POSTGRES_URL"])
    redis_url = os.environ["TEST_REDIS_URL"]
    parsed = urlparse(redis_url)
    allowed_host = parsed.hostname == "127.0.0.1" or (os.getenv("TRACESTORY_TEST_NETWORK") == "1" and parsed.hostname == "redis")
    if not allowed_host or parsed.port != 56381 or parsed.path != "/15":
        raise RuntimeError("Refusing Redis tests outside the dedicated test broker/database")
    broker = Redis.from_url(redis_url, socket_timeout=3)
    broker.ping()
    broker.flushdb()  # only disposable test service, database 15, after the strict guard above
    schema = "integration_test_" + uuid4().hex
    base = create_engine(url)
    with base.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped_url = url.update_query_dict({"options": "-csearch_path=" + schema})
    engine = create_engine(scoped_url)
    migrate_test_engine(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(reconciliation, "MAX_ATTEMPTS", 3)
    monkeypatch.setattr(ownership, "MAX_ATTEMPTS", 3)
    # Celery gives CELERY_BROKER_URL precedence over app.conf, including memory://
    # from the normal unit-test fixture. Both producer and subprocess must use Redis.
    monkeypatch.setenv("CELERY_BROKER_URL", redis_url)
    celery_app.conf.broker_url = redis_url
    workers = []
    logs = []

    def start(concurrency=1, provider_url=None):
        env = os.environ.copy()
        env.update(DATABASE_URL=scoped_url.render_as_string(hide_password=False), CELERY_BROKER_URL=redis_url,
                   GROQ_API_KEY="integration-test-only-not-a-real-key" if provider_url else "",
                   GROQ_BASE_URL=provider_url or "http://127.0.0.1:1/", PROCESSING_MAX_ATTEMPTS="3",
                   GROQ_TIMEOUT_SECONDS="15" if provider_url else "5",
                   TRACE_ASSEMBLY_IDLE_SECONDS="0", PYTHONPATH=str(Path.cwd() / "tests") + os.pathsep + str(Path.cwd()))
        log_path = tmp_path / ("worker-" + str(len(workers)) + ".log")
        log = log_path.open("w", encoding="utf-8"); logs.append(log)
        node = "hardening-" + uuid4().hex
        process = subprocess.Popen([sys.executable, "-m", "celery", "-A", "integration.worker_app:celery_app", "worker",
            "--pool=prefork", "--concurrency=" + str(concurrency), "-Q", "ingestion,enrichment", "-n", node,
            "--without-gossip", "--without-mingle", "--loglevel=INFO"], env=env, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True)
        workers.append(process)
        try:
            wait_until(lambda: process.poll() is None and celery_app.control.inspect(timeout=0.5).ping(), timeout=30)
        except Exception:
            log.flush()
            pytest.fail("Test worker startup failed: " + log_path.read_text(encoding="utf-8")[-3000:])
        return process, log_path

    try:
        yield SimpleNamespace(factory=factory, redis=broker, start=start, url=scoped_url, schema=schema)
    finally:
        for process in workers:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL); process.wait(timeout=5)
        for log in logs:
            log.close()
        engine.dispose()
        with base.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        base.dispose()
        broker.flushdb(); broker.close()
