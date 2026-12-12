from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
import os
from uuid import uuid4
import pytest
from sqlalchemy.engine import make_url
from conftest import verified_test_postgres_url


@pytest.fixture(params=["sqlite"] + (["postgresql"] if os.getenv("TEST_POSTGRES_URL") else []))
def migration_engine(tmp_path, request):
    if request.param == "sqlite":
        engine = create_engine("sqlite:///" + (tmp_path / "migration-test.db").as_posix())
        yield engine
        engine.dispose()
        return
    url = verified_test_postgres_url(os.environ["TEST_POSTGRES_URL"])
    schema = "migration_test_" + uuid4().hex
    base = create_engine(url)
    with base.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": "-csearch_path=" + schema})
    try:
        yield engine
    finally:
        engine.dispose()
        with base.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        base.dispose()


def test_fresh_migration_and_additive_rollback(migration_engine):
    engine = migration_engine
    config = Config("alembic.ini")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        tables = set(inspect(connection).get_table_names())
        assert {"spans", "trace_summaries", "incidents", "ingestion_requests", "trace_processing", "outbox_events", "ingestion_traces"} <= tables
        connection.execute(text("INSERT INTO spans (span_id, trace_id, service_name, operation_name, duration_ms, status) VALUES ('s','t','svc','op',1,'OK')"))
        command.downgrade(config, "0001")
        assert connection.execute(text("SELECT count(*) FROM spans")).scalar() == 1
        command.upgrade(config, "head")
        assert connection.execute(text("SELECT count(*) FROM spans")).scalar() == 1
    engine.dispose()


def test_adopts_existing_schema_without_deleting_rows(migration_engine):
    engine = migration_engine
    config = Config("alembic.ini")
    with engine.begin() as connection:
        # Model the pre-upgrade schema by applying only its frozen baseline.
        config.attributes["connection"] = connection
        command.upgrade(config, "0001")
        connection.execute(text("INSERT INTO trace_summaries (trace_id, summary) VALUES ('legacy','keep me')"))
        connection.execute(text("DROP TABLE alembic_version"))
        command.upgrade(config, "head")
        assert connection.execute(text("SELECT summary FROM trace_summaries WHERE trace_id='legacy'")).scalar() == "keep me"
    engine.dispose()


def test_adoption_refuses_incomplete_legacy_schema(migration_engine):
    config = Config("alembic.ini")
    with migration_engine.begin() as connection:
        connection.execute(text("CREATE TABLE spans (span_id VARCHAR PRIMARY KEY)"))
        config.attributes["connection"] = connection
        with pytest.raises(RuntimeError, match="Legacy schema preflight"):
            command.upgrade(config, "head")
