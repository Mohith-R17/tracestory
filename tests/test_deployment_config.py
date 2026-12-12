from pathlib import Path
import yaml


def test_compose_process_separation_and_migration_dependency():
    config = yaml.safe_load(Path("compose.yaml").read_text(encoding="utf-8"))
    services = config["services"]
    assert {"postgres", "redis", "migrate", "api", "worker", "dispatcher", "frontend"} <= services.keys()
    for name in ("api", "worker", "dispatcher"):
        assert services[name]["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
        assert "DATABASE_URL" in services[name]["environment"]
    assert "noeviction" in services["redis"]["command"]
    assert "ports" not in services["postgres"] and "ports" not in services["redis"]


def test_render_has_separate_workers_and_no_automatic_production_migration():
    config = yaml.safe_load(Path("render.yaml").read_text(encoding="utf-8"))
    services = {service["name"]: service for service in config["services"]}
    assert services["tracestory-worker"]["type"] == "worker"
    assert services["tracestory-dispatcher"]["type"] == "worker"
    assert services["tracestory-broker"]["maxmemoryPolicy"] == "noeviction"
    assert "alembic" not in services["tracestory-backend"]["startCommand"]
    assert "envVarGroups" not in config
