import json
from pathlib import Path

from streamlit.testing.v1 import AppTest

from intellinet.db import Database
from intellinet.config import Thresholds
from intellinet.dashboard_data import detail, devices, tickets


def panel(monkeypatch, tmp_path, service=False):
    path = tmp_path / "panel.db"
    monkeypatch.setenv("DB_PATH", str(path))
    monkeypatch.setenv("TARGET_MODE", "sim")
    monkeypatch.setenv("LLM_PROVIDER", "rules")
    monkeypatch.setenv("DASHBOARD_RUNTIME", "service" if service else "embedded")
    app = AppTest.from_file(Path(__file__).resolve().parents[1] / "dashboard.py", default_timeout=60)
    app.run()
    assert not app.exception
    return app, Database(str(path))


def test_pause_verify_rollback_and_hold(tmp_path, monkeypatch):
    app, db = panel(monkeypatch, tmp_path)
    assert any("Simulation only" in w.value for w in app.warning)
    app.sidebar.selectbox[1].select(next(x for x in app.sidebar.selectbox[1].options if "Priority Overload" in x))
    app.sidebar.checkbox[0].check()
    app.sidebar.button[0].click().run()
    assert not app.exception
    assert db.all_incidents()[0]["status"] == "VERIFYING"
    next(b for b in app.button if "Verify Fresh" in b.label).click().run()
    assert not app.exception
    inc = db.all_incidents()[0]
    assert inc["status"] == "ESCALATED"
    assert json.loads(inc["verify_result"])["rollback"]["hash_verified"]
    assert any("Rollback verified" in s.value for s in app.success)
    assert any(db.get_backup(inc["backup_id"])["sha256"] in c.value for c in app.code)
    for _ in range(2):
        app.sidebar.button[1].click().run()
    assert len(db.all_incidents()) == 1
    db.close()


def test_rejection_never_writes(tmp_path, monkeypatch):
    app, db = panel(monkeypatch, tmp_path)
    app.sidebar.selectbox[1].select(next(x for x in app.sidebar.selectbox[1].options if "ARP Punt" in x))
    app.sidebar.button[0].click().run()
    next(b for b in app.button if "Reject" in b.label).click().run()
    assert not app.exception
    inc = db.all_incidents()[0]
    assert inc["status"] == "ESCALATED" and not inc["backup_id"]
    assert db.latest_approval(inc["id"])["decision"] == "REJECTED"
    assert inc["detection_time_s"] == 22.5
    db.close()


def test_service_dashboard_does_not_create_fake_samples(tmp_path, monkeypatch):
    import httpx
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: httpx.Response(200, json={"ready": True}))
    app, db = panel(monkeypatch, tmp_path, service=True)
    assert not db.latest_samples()
    assert not any("Reset" in b.label or "4-Fault" in b.label for b in app.button)
    payloads = []

    def post(url, **kwargs):
        payloads.append(kwargs["json"])
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)
    app.sidebar.button[0].click().run()
    assert not app.exception and payloads[0]["cause"] == "DEBUG_ENABLED"
    assert not db.all_incidents()
    db.close()


def test_dashboard_does_not_claim_unverified_rollback(tmp_path, monkeypatch):
    import httpx
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: httpx.Response(200, json={"ready": True}))
    app, db = panel(monkeypatch, tmp_path, service=True)
    iid = db.create_incident(device="sw4", ip="127.0.0.1", issue_type="CONGESTION",
                             interface=None, status="ESCALATED", trigger={}, mode="closed_loop",
                             detected_at=db.clock.now())
    db.update_incident(iid, verify_result={"passed": False, "reason": "drops",
                                         "rollback": {"hash_verified": False, "ok": False}})
    db.add_eval_result(run_id="test", mode="closed_loop", scenario="cong_priority_overload_rollback",
                       issue_type="CONGESTION", auto_resolved=0, rolled_back=0, outcome="ESCALATED", detected=1)
    db.add_eval_result(run_id="test", mode="baseline", scenario="cong_priority_overload_rollback",
                       issue_type="CONGESTION", auto_resolved=0, rolled_back=0, outcome="MISSED", detected=0)
    app.run()
    assert not app.exception
    assert any("Rollback unconfirmed" in e.value for e in app.error)
    assert next(m for m in app.metric if m.label == "Verified rollback trials").value == "0 / 1"
    db.close()


def test_explicit_empty_write_list_stays_read_only(tmp_path, monkeypatch):
    monkeypatch.setenv("WRITE_ALLOWLIST", "")
    app, db = panel(monkeypatch, tmp_path)
    app.sidebar.button[0].click().run()
    assert not app.exception
    result = db.all_incidents()[0]
    assert result["status"] == "ESCALATED" and not result["backup_id"]
    db.close()


def test_network_map_live_showcase_and_replay(tmp_path, monkeypatch):
    monkeypatch.setenv("INTELLINET_PANEL_DEMO", "1")
    monkeypatch.setenv("DASHBOARD_APPROVAL_TOKEN", "")
    app, db = panel(monkeypatch, tmp_path)
    limits = Thresholds()
    try:
        rows = tickets(db.all_incidents(), True)
        assert len(rows) == 4 and sum(t["verified"] for t in rows) == 2
        pending = rows[0]
        assert pending["dev"] == "SW3" and pending["status"] == "AWAITING_APPROVAL"
        assert not db.incident(pending["id"])["backup_id"]
        switches = devices(db, db.latest_samples(), True, limits)
        assert [s["state"] for s in switches[:4]] == ["Link up", "Link up", "Link down", "Congested"]
        congestion = detail(db, db.incident(rows[1]["id"]), limits, replay=True)
        assert congestion["rollback"] is True and congestion["passed"] is False
        assert congestion["series"][-1][1] == congestion["after"] == 20
        # A zero-duration verifier poll must not create a false recovery.
        assert all(value > 0 for _, value, _ in congestion["series"][1:])
        iid = pending["id"]
        for action, expected in (("approve", "VERIFYING"), ("verify", "RESOLVED")):
            app.session_state["network_request"] = {"action": action, "id": iid}
            app.run()
            assert not app.exception and db.incident(iid)["status"] == expected
            assert app.session_state["network_selected"] == iid
        repair = detail(db, db.incident(iid), limits, replay=True)
        assert repair["before"] == 0 and repair["after"] == 1
        assert repair["passed"] and repair["backup"]
        assert devices(db, db.latest_samples(), True, limits)[2]["state"] == "Link up"
        assert len(db.all_incidents()) == 4
    finally:
        db.close()


def test_map_rejects_invalid_preset_and_unauthorized_approval(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHBOARD_APPROVAL_TOKEN", "test-operator-only")
    app, db = panel(monkeypatch, tmp_path)
    try:
        app.session_state["network_request"] = {"action": "inject", "device": 0, "preset": -1}
        app.run()
        assert not app.exception and not db.all_incidents()
        app.session_state["network_request"] = {"action": "inject", "device": 2, "preset": 6}
        app.run()
        iid = db.all_incidents()[0]["id"]
        app.session_state["network_request"] = {"action": "approve", "id": iid}
        app.run()
        assert not app.exception and db.pending_approval(iid)
        assert not db.incident(iid)["backup_id"]
    finally:
        db.close()


def test_empty_service_has_no_invented_links(tmp_path):
    db = Database(str(tmp_path / "empty.db"))
    try:
        assert all(s["state"] == "Unknown" for s in devices(db, [], True, Thresholds()))
        assert not devices(db, [], False, Thresholds())
    finally:
        db.close()
