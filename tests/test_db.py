from intellinet.clock import VirtualClock
from intellinet.config import Settings
from intellinet.db import Database


def make_db():
    return Database(":memory:", VirtualClock(1_000_000.0))


def test_incident_lifecycle_and_dedupe():
    db = make_db()
    iid = db.create_incident(device="sw1", ip="10.0.0.1", issue_type="HIGH_CPU", interface=None,
                             status="OPEN", trigger={"cpu": 95}, detected_at=1_000_010.0,
                             mode="closed_loop", fault_injected_at=1_000_000.0)
    inc = db.get_incident(iid)
    assert inc["detection_time_s"] == 10.0
    assert db.active_incident("sw1", "HIGH_CPU", None)["id"] == iid
    assert db.active_incident("sw1", "PACKET_LOSS", None) is None

    db.update_incident(iid, status="RESOLVED", risk_reasons=["a", "b"])
    assert db.active_incident("sw1", "HIGH_CPU", None) is None
    assert db.get_incident(iid)["risk_reasons"] == '["a", "b"]'


def test_backup_hash_and_approvals_and_outbox():
    db = make_db()
    bid = db.add_backup(1, "sw1", "hostname sw1\n", "flash:x.cfg")
    assert len(db.get_backup(bid)["sha256"]) == 64

    db.request_approval(7)
    assert db.request_approval(7) == db.pending_approval(7)["id"]  # no duplicates
    assert db.decide_approval(7, "APPROVED", "op", "discord")
    assert not db.decide_approval(7, "REJECTED", "op", "discord")  # already decided
    assert db.latest_approval(7)["decision"] == "APPROVED"

    oid = db.enqueue("ALERT", 7, {"x": 1})
    assert [r["id"] for r in db.unsent()] == [oid]
    db.mark_sent(oid, "msg-1")
    assert db.unsent() == []
    assert any(a["action"] == "approved" for a in db.query("SELECT * FROM audit_log"))


def test_settings_have_no_secrets_by_default(monkeypatch):
    for k in ("DNAC_PASSWORD", "LAB_PASSWORD", "DISCORD_BOT_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    s = Settings()
    assert s.dnac_password == "" and s.lab_password == "" and s.discord_bot_token == ""
    assert s.llm_provider == "ollama"
