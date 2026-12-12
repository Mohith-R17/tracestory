import ast
from pathlib import Path
import re
import shlex

from alembic.config import Config
from alembic.script import ScriptDirectory
import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
PYTHON_SERVICES = ("tracestory-staging-api", "tracestory-staging-worker", "tracestory-staging-dispatcher")


def render_config():
    return yaml.safe_load((ROOT / "render.yaml").read_text(encoding="utf-8"))


def direct_env(service):
    return {item["key"]: item for item in service.get("envVars", []) if "key" in item}


def effective_env(config, service):
    groups = {group["name"]: group["envVars"] for group in config.get("envVarGroups", [])}
    merged = {}
    for item in service.get("envVars", []):
        if "fromGroup" in item:
            for variable in groups[item["fromGroup"]]:
                assert variable["key"] not in merged, "Avoid ambiguous environment-group precedence"
                merged[variable["key"]] = variable
    # Render gives direct service variables precedence over environment groups.
    merged.update(direct_env(service))
    return merged


def test_compose_process_separation_and_migration_dependency():
    config = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    services = config["services"]
    assert {"postgres", "redis", "migrate", "api", "worker", "dispatcher", "frontend"} <= services.keys()
    for name in ("api", "worker", "dispatcher"):
        assert services[name]["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
        assert "DATABASE_URL" in services[name]["environment"]
    assert "noeviction" in services["redis"]["command"]
    assert "ports" not in services["postgres"] and "ports" not in services["redis"]


def test_render_staging_is_private_and_has_separate_processes_without_auto_migrations():
    config = render_config()
    services = {service["name"]: service for service in config["services"]}
    api = services["tracestory-staging-api"]
    frontend = services["tracestory-staging-frontend"]
    worker = services["tracestory-staging-worker"]
    dispatcher = services["tracestory-staging-dispatcher"]
    broker = services["tracestory-staging-broker"]
    database, = config["databases"]
    assert worker["type"] == dispatcher["type"] == "worker"
    assert frontend["runtime"] == "static"
    assert broker["maxmemoryPolicy"] == "noeviction"
    assert broker["persistenceMode"] == "journal-snapshot"
    assert broker["ipAllowList"] == database["ipAllowList"] == []
    assert database["databaseName"] == "tracestory_staging"
    assert api["healthCheckPath"] == "/ready"
    def env(service):
        return effective_env(config, service)

    assert env(api)["TRACESTORY_API_KEYS"]["generateValue"] is True
    assert env(api)["TRACESTORY_LOCAL_MODE"]["value"] == "0"
    assert env(api)["GROQ_API_KEY"]["sync"] is False
    assert env(api)["FRONTEND_ORIGIN"]["sync"] is False
    assert env(worker)["GROQ_API_KEY"] == {"key": "GROQ_API_KEY", "sync": False}
    assert "GROQ_API_KEY" not in env(dispatcher)
    assert set(env(frontend)) == {"NODE_VERSION", "REACT_APP_API_URL"}
    assert env(frontend)["REACT_APP_API_URL"]["fromService"]["envVarKey"] == "RENDER_EXTERNAL_URL"
    for service in (api, worker, dispatcher):
        assert env(service)["DATABASE_URL"]["fromDatabase"]["name"] == database["name"]
        assert env(service)["CELERY_BROKER_URL"]["fromService"]["name"] == broker["name"]
        assert service["region"] == broker["region"] == database["region"]
        if service is not api:
            assert not {"TRACESTORY_API_KEYS", "TRACESTORY_API_KEY"} & env(service).keys()
        assert "disk" not in service
    for service in (frontend, api, worker, dispatcher):
        assert service["branch"] == "feature/async-processing-architecture"
        assert service["autoDeployTrigger"] == "off"
        assert "preDeployCommand" not in service
        assert "alembic" not in service.get("startCommand", "") + service["buildCommand"]
        for item in service["envVars"]:
            if "fromService" in item:
                source = services[item["fromService"]["name"]]
                assert source.get("runtime") != "static"
    for group in config["envVarGroups"]:
        assert all("value" in item and "sync" not in item for item in group["envVars"])


def test_groq_secrets_are_independent_and_never_inherited_or_referenced():
    config = render_config()
    for service in config["services"]:
        env = effective_env(config, service)
        if service["name"] in {"tracestory-staging-api", "tracestory-staging-worker"}:
            expected = {"key": "GROQ_API_KEY", "sync": False}
            assert direct_env(service)["GROQ_API_KEY"] == expected
            assert env["GROQ_API_KEY"] == expected
        else:
            assert "GROQ_API_KEY" not in env
        assert all(item.get("fromService", {}).get("envVarKey") != "GROQ_API_KEY"
                   for item in env.values())
    for group in config["envVarGroups"]:
        assert not {"GROQ_API_KEY", "TRACESTORY_API_KEYS", "TRACESTORY_API_KEY"} & {
            item["key"] for item in group["envVars"]}


@pytest.mark.parametrize("name", PYTHON_SERVICES)
def test_effective_process_environment_includes_runtime_group(name):
    config = render_config()
    service = next(service for service in config["services"] if service["name"] == name)
    env = effective_env(config, service)
    required = {"DATABASE_URL", "CELERY_BROKER_URL", "PYTHON_VERSION", "DB_POOL_SIZE", "DB_MAX_OVERFLOW",
                "TRACE_ASSEMBLY_IDLE_SECONDS", "TRACE_ASSEMBLY_MAX_SECONDS", "PROCESSING_MAX_ATTEMPTS",
                "RETRY_MAX_SECONDS", "TASK_TIME_LIMIT", "REDIS_VISIBILITY_TIMEOUT",
                "OUTBOX_LEASE_SECONDS", "OUTBOX_POLL_SECONDS"}
    assert required <= env.keys()
    assert {"DATABASE_URL", "CELERY_BROKER_URL"} <= direct_env(service).keys()
    assert "DB_POOL_SIZE" not in direct_env(service)  # Exercise actual group expansion.
    assert int(env["DB_POOL_SIZE"]["value"]) > 0
    assert int(env["REDIS_VISIBILITY_TIMEOUT"]["value"]) > int(env["TASK_TIME_LIMIT"]["value"])
    assert int(env["OUTBOX_LEASE_SECONDS"]["value"]) >= int(env["TASK_TIME_LIMIT"]["value"]) + 30


def test_documented_migration_matches_real_head_and_staging_target():
    # ScriptDirectory reads revision modules; it never runs migrations/env.py or upgrades.
    migration_config = Config(str(ROOT / "alembic.ini"))
    migration_config.set_main_option("script_location", str(ROOT / "migrations"))
    heads = ScriptDirectory.from_config(migration_config).get_heads()
    assert heads == ["0003"]
    docs = (ROOT / "docs/deployment.md").read_text(encoding="utf-8")
    staging = docs.split("### One-time staging migration and first-deployment checklist", 1)[1]
    staging = staging.split("## Configuration", 1)[0]
    targets = re.findall(r'MIGRATION_DATABASE_URL="\$DATABASE_URL" alembic upgrade (\w+)', staging)
    assert targets == heads
    database, = render_config()["databases"]
    assert re.search(r"url\.database == ['\"]" + re.escape(database["databaseName"]) + r"['\"]", staging)
    assert re.search(r"url\.username == ['\"]" + re.escape(database["user"]) + r"['\"]", staging)


def test_worker_installs_migration_dependencies_from_repository_root():
    worker = next(service for service in render_config()["services"]
                  if service["name"] == "tracestory-staging-worker")
    assert worker.get("rootDir", ".") == "."
    assert shlex.split(worker["buildCommand"]) == ["pip", "install", "-r", "requirements.txt"]
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    for package in ("alembic", "SQLAlchemy", "psycopg[binary]"):
        assert re.search(r"(?mi)^" + re.escape(package) + r"[=<>!~]", requirements)
    assert (ROOT / "alembic.ini").is_file()
    assert (ROOT / "migrations/env.py").is_file()


def test_start_commands_reference_actual_exports_and_dispatcher_main():
    services = {service["name"]: service for service in render_config()["services"]}
    api = shlex.split(services["tracestory-staging-api"]["startCommand"])
    worker = shlex.split(services["tracestory-staging-worker"]["startCommand"])
    assert api[0] == "uvicorn" and api[api.index("--host") + 1] == "0.0.0.0"
    assert api[api.index("--port") + 1] == "$PORT"
    assert worker[0] == "celery" and "worker" in worker
    assert set(worker[worker.index("-Q") + 1].split(",")) == {"ingestion", "enrichment"}
    for target, constructor in ((api[1], "FastAPI"), (worker[worker.index("-A") + 1], "Celery")):
        module, export = target.split(":")
        tree = ast.parse((ROOT / (module.replace(".", "/") + ".py")).read_text(encoding="utf-8"))
        assert any(isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                   and isinstance(node.value.func, ast.Name) and node.value.func.id == constructor
                   and any(isinstance(name, ast.Name) and name.id == export for name in node.targets)
                   for node in tree.body)
    command = shlex.split(services["tracestory-staging-dispatcher"]["startCommand"])
    assert command[:2] == ["python", "-m"] and len(command) == 3
    tree = ast.parse((ROOT / (command[2].replace(".", "/") + ".py")).read_text(encoding="utf-8"))
    assert any(isinstance(node, ast.FunctionDef) and node.name == "main" for node in tree.body)
    guard = next(node for node in tree.body if isinstance(node, ast.If)
                 and ast.unparse(node.test) == "__name__ == '__main__'")
    assert any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "main"
               for node in ast.walk(guard))


@pytest.mark.parametrize("key", [None, ""], ids=["missing-key", "empty-key"])
def test_optional_groq_fallback_never_constructs_provider_client(monkeypatch, key):
    from backend.services import llm

    if key is None:
        monkeypatch.delenv("GROQ_API_KEY", raising=False)
    else:
        monkeypatch.setenv("GROQ_API_KEY", key)
    calls = []

    def forbid_provider_client(*args, **kwargs):
        calls.append(True)
        raise AssertionError("No Groq client may be constructed without a key")

    monkeypatch.setattr(llm, "Groq", forbid_provider_client)
    result = llm.complete("synthetic trace evidence", "usable fallback")
    # Checking calls separately catches construction attempts even if complete() catches errors.
    assert calls == []
    assert result.output == "usable fallback" and result.source == "fallback"
    assert result.success is False and result.retryable is False and result.error is None
