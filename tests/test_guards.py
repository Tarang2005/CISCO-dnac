import json

import pytest

from intellinet.config import Settings
from intellinet.diagnosis import Diagnoser
from intellinet.discord_bot import handle_button_decision
from intellinet.drivers import ReadOnlyDriverError, WriteNotAllowedError
from intellinet.llm_adapter import adapt_team_result
from intellinet.mcp_server import GuardrailError
from intellinet.playbooks import PlaybookError, render_playbook_commands
from test_mcp import make_env
from test_safety import make_safety_env, detect_and_diagnose


def uplink():
    net, clock, db, col, det, ev, diag, safety = make_safety_env()
    net.inject("sw1", "INTERFACE_FAILURE", "ADMIN_SHUTDOWN", "GigabitEthernet1/0/1")
    inc, bundle = detect_and_diagnose(clock, col, det, ev, diag)
    safety.gate_and_act(inc, bundle)
    return net, clock, db, inc["id"], bundle, safety


def test_command_and_device_boundaries():
    net, _, client, db, driver, tools, _ = make_env()
    for command in ("show version\n", "show interfaces | reload", "show running-config ; end"):
        with pytest.raises(ReadOnlyDriverError):
            driver.run_show("sw1", command)
        with pytest.raises(GuardrailError):
            tools.run_show_command("sw1", command)
    with pytest.raises(WriteNotAllowedError):
        tools.backup_running_config("dist1", 4)
    for pb, params in [("PB_UNKNOWN", {}), ("PB_DISABLE_DEBUG", {"extra": "reload"}),
                       ("PB_INTF_NO_SHUT", {"interface": "Gi1/0/1\n"})]:
        with pytest.raises(PlaybookError):
            render_playbook_commands(pb, params)
    response = client.post("/sim/ssh/sw1", json={"mode": "config",
                           "commands": ["interface GigabitEthernet1/0/1", "shutdown", "reload"]})
    assert response.status_code == 400 and net.devices["sw1"].ifaces["GigabitEthernet1/0/1"].oper_up
    assert client.post("/sim/faults", json={"device": "sw1", "issue_type": "HIGH_CPU",
                       "cause": "RUNAWAY_PROCESS", "params": {"process": "<script>"}}).status_code == 400
    with pytest.raises(GuardrailError):
        tools.apply_playbook("sw1", "PB_DISABLE_DEBUG", 42, incident_id=1)
    assert db.query("SELECT * FROM audit_log WHERE ok=0")


def test_expiry_and_default_denial():
    net, clock, db, iid, bundle, safety = uplink()
    assert not handle_button_decision(db, Settings(), iid, "APPROVED", "123", "test")[0]
    clock.advance(300)
    assert not db.decide_approval(iid, "APPROVED", "late", "dashboard")
    assert db.latest_approval(iid)["decision"] == "EXPIRED"
    assert safety.check_approval(iid)["status"] == "ESCALATED"
    assert not net.devices["sw1"].flash


def test_cannot_skip_approval_or_reuse_another_backup():
    net, clock, db, iid, bundle, safety = uplink()
    tools = safety.tools
    b = tools.backup_running_config("sw1", iid)
    assert "hostname" not in db.get_backup(b["backup_id"])["config_text"]
    for other in [None, iid + 1, iid]:
        with pytest.raises(GuardrailError):
            tools.apply_playbook("sw1", "PB_INTF_NO_SHUT", b["backup_id"],
                                 {"interface": bundle.interface}, other, False)
    with pytest.raises(GuardrailError):
        tools.rollback_config("sw1", b["backup_id"], iid + 1)
    db.decide_approval(iid, "APPROVED", "operator", "dashboard")
    db.update_incident(iid, playbook_id="PB_INTF_ERRDISABLE_RECOVER")
    assert not db.authorized(iid)
    assert safety.check_approval(iid)["status"] == "ESCALATED"


def test_approval_expires_between_click_and_execution():
    net, clock, db, iid, bundle, safety = uplink()
    db.decide_approval(iid, "APPROVED", "operator", "dashboard")
    clock.advance(310)
    assert safety.check_approval(iid)["status"] == "ESCALATED"
    assert not net.devices["sw1"].flash


@pytest.mark.parametrize("failure", ["unreachable", "hash_mismatch", "rollback_error", "poll_error"])
def test_failed_verification_and_rollback_outcomes(monkeypatch, failure):
    net, clock, db, iid, bundle, safety = uplink()
    db.decide_approval(iid, "APPROVED", "operator", "dashboard")
    assert safety.check_approval(iid)["status"] == "VERIFYING"
    clock.advance(21)

    def fail(*args, **kwargs):
        raise TimeoutError("sensitive detail")

    monkeypatch.setattr(safety.collector, "poll_device", fail)
    if failure == "rollback_error":
        monkeypatch.setattr(safety.tools.driver, "run_write_exec", fail)
    elif failure == "hash_mismatch":
        monkeypatch.setattr(safety.tools.driver, "run_show", lambda *args: "wrong")
    elif failure == "unreachable":
        monkeypatch.undo()
        monkeypatch.setattr(safety.tools, "get_device_health", lambda **kw: [{"name": "sw1"}])
    result = safety.verify_if_due(iid)
    assert result["status"] == "ESCALATED"
    vr = json.loads(result["verify_result"])
    assert vr["passed"] is False
    assert vr["rollback"]["ok"] == (failure in ("poll_error", "unreachable"))
    assert "sensitive detail" not in str(db.query("SELECT * FROM audit_log"))


def test_future_module_validation():
    net, clock, db, iid, bundle, safety = uplink()
    result = dict(root_cause_category="ADMIN_SHUTDOWN", explanation="Port is administratively down.",
                  confidence=0.89, playbook_id="PB_INTF_NO_SHUT", evidence_references=["cli-1"],
                  escalation_recommended=False)

    def adapt(**overrides):
        return adapt_team_result(lambda data: json.dumps({**result, **overrides}), bundle, {"sw1"})

    assert json.loads(adapt())["playbook_id"] == "PB_INTF_NO_SHUT"
    assert json.loads(adapt(escalation_recommended=True))["playbook_id"] == "PB_ESCALATE_ONLY"
    for bad in ({"playbook_id": "PB_INTF_ERRDISABLE_RECOVER"}, {"playbook_id": "made-up"},
                {"explanation": "configure terminal"}, {"explanation": "interface GigabitEthernet1/0/1"}, {"evidence_references": ["unknown"]},
                {"cli": "reload"}, {"confidence": "1"}):
        with pytest.raises(ValueError):
            adapt(**bad)
    with pytest.raises(ValueError):
        adapt_team_result(lambda data: "", bundle, set())
    for raw in ("{", '{"x":1,"x":1}', json.dumps({**json.loads(adapt()), "target_interface": "Gi1/0/6"})):
        with pytest.raises(ValueError):
            Diagnoser._validate_llm_output(raw, bundle.issue_type, bundle.interface)


def test_db_scope_isolates_modes_and_demos(tmp_path):
    from intellinet.db import Database
    db = Database(str(tmp_path / "test.db"))
    db.bind("sim", "closed_loop", "service")
    with pytest.raises(ValueError):
        db.bind("sim", "closed_loop", "embedded")
    with pytest.raises(ValueError):
        db.bind("lab", "closed_loop", "service")
    db.close()


def test_team_hook_low_confidence_unavailability_and_redaction(monkeypatch):
    from intellinet.validation import redact

    _, _, db, iid, bundle, safety = uplink()
    settings = Settings(llm_provider="ollama", write_allowlist=["sw1"])
    diagnoser = Diagnoser(settings, db)
    diagnoser.team_module = lambda payload: json.dumps({
        "root_cause_category": "ADMIN_SHUTDOWN", "confidence": 0.3,
        "explanation": "Uncertain interface state.", "playbook_id": "PB_INTF_NO_SHUT",
        "evidence_references": ["topology"], "escalation_recommended": False,
    })
    assert diagnoser.diagnose(db.incident(iid), bundle).playbook_id == "PB_ESCALATE_ONLY"

    def unavailable(payload):
        raise TimeoutError("private-test-value")

    diagnoser.team_module = unavailable
    result = diagnoser.diagnose(db.incident(iid), bundle)
    assert result.playbook_id == "PB_INTF_NO_SHUT"
    assert db.incident(iid)["diagnosis_source"] == "llm->rules"
    assert "private-test-value" not in str(db.query("SELECT * FROM audit_log"))
    monkeypatch.setenv("LAB_PASSWORD", "private-test-value")
    assert "private-test-value" not in redact("warning: private-test-value")
    assert "untrusted" not in redact("enable secret untrusted")


def test_webhook_errors_hide_url(monkeypatch, capsys):
    import webhook
    import requests

    class Stub:
        def cursor(self):
            return self

        def execute(self, *args):
            return self

        def fetchone(self):
            return (1, "demo", "loopback", "test")

        def close(self):
            pass

    def offline(*args, **kwargs):
        raise requests.ConnectionError("private-webhook-path")

    monkeypatch.setattr(webhook.sqlite3, "connect", lambda *args: Stub())
    monkeypatch.setattr(webhook.requests, "post", offline)
    webhook.send_alert()
    out = capsys.readouterr().out
    assert "unavailable" in out and "private-webhook-path" not in out
