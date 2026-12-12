"""Force isolation before application imports; never inherit the user's database."""
import os
import tempfile
from pathlib import Path

_test_root = tempfile.TemporaryDirectory(prefix="tracestory-test-")
os.environ["DATABASE_URL"] = "sqlite:///" + (Path(_test_root.name) / "test.db").as_posix()
os.environ["GROQ_API_KEY"] = ""
os.environ["TRACE_ASSEMBLY_IDLE_SECONDS"] = "0"
os.environ["CELERY_BROKER_URL"] = "memory://"
os.environ["TRACESTORY_TESTING"] = "1"
os.environ["FRONTEND_ORIGIN"] = "http://localhost:3000"

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from backend.database import Base
import backend.models


def verified_test_postgres_url(raw):
    from sqlalchemy.engine import make_url
    url = make_url(raw)
    if url.host != "127.0.0.1" or not (url.database or "").startswith("tracestory_test_") or (url.port or 5432) < 55000:
        raise RuntimeError("Refusing PostgreSQL test setup outside a dedicated loopback test database")
    return url


def pytest_configure(config):
    root = Path(__file__).resolve().parents[1] / ".test-artifacts"
    root.mkdir(exist_ok=True)
    config.option.basetemp = tempfile.mkdtemp(prefix="run-", dir=root)


@pytest.fixture(params=["sqlite"] + (["postgresql"] if os.getenv("TEST_POSTGRES_URL") else []))
def db_session(tmp_path, request):
    if request.param == "postgresql":
        from uuid import uuid4
        from sqlalchemy import text
        url = verified_test_postgres_url(os.environ["TEST_POSTGRES_URL"])
        schema = "test_" + uuid4().hex
        base_engine = create_engine(url)
        with base_engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        engine = base_engine.execution_options(schema_translate_map={None: schema})
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, expire_on_commit=False)
        with factory() as session:
            session.info["test_factory"] = factory
            yield session
        # Only the random schema just created by this fixture is removed.
        with base_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        base_engine.dispose()
        return
    path = tmp_path / "isolated-test.db"
    assert "test" in str(path), "Refusing non-test database setup"
    engine = create_engine("sqlite:///" + path.as_posix(), connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        session.info["test_factory"] = factory
        yield session
    engine.dispose()
