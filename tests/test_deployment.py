from pathlib import Path

import pytest
import yaml

from intellinet.demo import demo_env, verify_trace


def test_persistent_database_and_private_simulator():
    services = yaml.safe_load(Path("docker-compose.yml").read_text())["services"]
    assert set(services) == {"dashboard", "database", "engine", "simulator"}
    assert "ports" not in services["simulator"]
    assert services["dashboard"]["ports"] == ["127.0.0.1:8501:8501"]
    for name in ("database", "engine", "dashboard"):
        assert services[name]["volumes"] == ["state:/data"]
        assert services[name]["environment"]["TARGET_MODE"] == "sim"
    for name in ("simulator", "engine", "dashboard"):
        assert name in services[name]["healthcheck"]["test"]
    assert "USER 10001" in Path("Dockerfile").read_text()


def test_demo_isolation(monkeypatch, tmp_path):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "must not escape")
    monkeypatch.setenv("DNAC_PASSWORD", "must not escape")
    monkeypatch.setenv("TARGET_MODE", "lab")
    env = demo_env(tmp_path)
    assert "DISCORD_WEBHOOK_URL" not in env and "DNAC_PASSWORD" not in env
    assert env["TARGET_MODE"] == "sim" and env["LLM_PROVIDER"] == "rules"
    assert Path(env["DB_PATH"]).parent == tmp_path
    from intellinet.db import Database
    Database(env["DB_PATH"]).close()
    with pytest.raises(RuntimeError):
        verify_trace(env["DB_PATH"])
