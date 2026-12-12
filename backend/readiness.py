from pathlib import Path
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from backend.database import Base
from backend.security import access_configured


def check_ready(db, host):
    checks = {"database": "unavailable", "schema": "unverified", "access": "ok" if access_configured(host) else "not_configured"}
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = "ok"
        inspector = inspect(db.connection())
        tables = set(inspector.get_table_names())
        if "alembic_version" not in tables:
            checks["schema"] = "missing_migrations"
        else:
            root = Path(__file__).resolve().parents[1]
            config = Config(str(root / "alembic.ini"))
            config.set_main_option("script_location", str(root / "migrations"))
            expected = set(ScriptDirectory.from_config(config).get_heads())
            actual = set(db.execute(text("SELECT version_num FROM alembic_version")).scalars())
            complete = actual == expected and set(Base.metadata.tables) <= tables
            if complete:
                complete = all(set(table.columns.keys()) <= {c["name"] for c in inspector.get_columns(name)}
                               for name, table in Base.metadata.tables.items())
            checks["schema"] = "ok" if complete else "missing_migrations"
    except Exception:
        # Neither SQL exception text nor database URLs are returned to unauthenticated health callers.
        pass
    ready = all(value == "ok" for value in checks.values())
    return ready, {"status": "ready" if ready else "not_ready", "checks": checks}
