import json
import logging
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from intellinet.config import Settings
from intellinet.db import Database
from intellinet.discord_bot import flush_outbox_via_webhook
from intellinet.drivers import DnacHttpDriver, SshLabDriver
from intellinet.engine import SelfHealingEngine, run_showcase_demo
from intellinet.ops import JsonFormatter, health, heartbeat, metrics
from intellinet.sim.server import create_app


@pytest.mark.parametrize("key,value", [
    ("POLL_INTERVAL_S", "zero"), ("ENGINE_MODE", "live"), ("TARGET_MODE", "live"),
    ("VERIFY_WAIT_S", "nan"), ("CPU_OK_PCT", "99"), ("LLM_MIN_CONFIDENCE", "0"),
    ("RETRIES", "-1"), ("SIM_BASE_URL", "http://user:pass@example.org"),
    ("DISCORD_BOT_TOKEN", "test-only"), ("WRITE_ALLOWLIST", "sw1; sw2"),
    ("DNAC_VERIFY_SSL", "sometimes"), ("CONSECUTIVE_POLLS", "0"),
])
def test_settings_reject_invalid_values(monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        Settings.from_env()


def test_health_and_heartbeat_liveness(tmp_path, monkeypatch):
    settings = Settings(db_path=str(tmp_path / "check.db"))
    assert health(settings, "database") == {"database": False}
    db = Database(settings.db_path)
    assert not health(settings, "engine")["engine"]
    heartbeat(db, "ready")
    assert health(settings, "engine")["engine"]
    with TestClient(create_app()) as sim:
        assert sim.get("/healthz").json() == {"ready": True, "simulated": True}
        monkeypatch.setattr(httpx, "get", lambda url, timeout: (
            sim.get("/healthz") if "8800" in url else httpx.Response(200, text="ok")))
        assert all(health(settings, "dashboard").values())
    monkeypatch.setattr("intellinet.ops.time.time", lambda: 1e12)
    assert not health(settings, "engine")["engine"]
    db.close()


def test_aggregate_metrics_clean_showcase(tmp_path):
    path = str(tmp_path / "show.db")
    run_showcase_demo(path)
    db = Database(path)
    values = metrics(db)
    assert values == {"incidents": 4, "detection_s": 30, "diagnosis_s": 0,
                      "remediation_s": 0, "mttr_s": 34, "auto_resolution_pct": 50,
                      "approval_pct": 100, "rollback_pct": 25, "escalation_pct": 25,
                      "failed_verifications": 1}
    assert all(isinstance(x, (int, float)) for x in values.values())
    db.close()


def test_retry_reads_and_delivery(monkeypatch):
    calls = []

    def handler(req):
        calls.append(req.url.path)
        if calls.count(req.url.path) == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"Token": "temporary", "response": []})

    with httpx.Client(base_url="http://sim", transport=httpx.MockTransport(handler)) as client:
        assert DnacHttpDriver("http://sim", client=client).get_devices() == []
        assert len(calls) == 4
        db = Database(":memory:")
        db.enqueue("ALERT", 1, {})
        assert flush_outbox_via_webhook(db, "http://sim/test", client) == 1
        assert calls.count("/test") == 2
        db.close()

    attempts = []

    def connect(**kwargs):
        attempts.append(kwargs)
        if len(attempts) == 1:
            raise TimeoutError()
        return "session"

    ssh = SshLabDriver("lab/inventory.json", connect_fn=connect)
    assert ssh._connect("sw1") == "session"
    assert attempts[0]["conn_timeout"] == 15 and attempts[0]["ssh_strict"]


def test_loop_recovers_and_shuts_down(monkeypatch, caplog):
    db = Database(":memory:")
    cfg = Settings(llm_provider="rules", poll_interval_s=0.01)
    driver = DnacHttpDriver("http://sim")
    engine = SelfHealingEngine(cfg, db, driver)
    stop = threading.Event()
    calls = []

    def step():
        calls.append(1)
        if len(calls) == 1:
            raise TimeoutError("private-value")
        stop.set()

    monkeypatch.setattr(engine, "step", step)
    with caplog.at_level(logging.INFO, logger="intellinet"):
        engine.run_forever(stop)
        db.audit("risk", "ENGINE", "test", incident_id=123, detail={"device": "private-value"})
    assert len(calls) == 2 and "private-value" not in caplog.text
    record = json.loads(JsonFormatter().format(caplog.records[-1]))
    assert record["incident_id"] == 123 and record["correlation_id"] == "incident-123"
    driver.close()
    db.close()
