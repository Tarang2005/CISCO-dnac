from fastapi.testclient import TestClient

from intellinet.clock import VirtualClock
from intellinet.config import Settings, Thresholds
from intellinet.db import Database
from intellinet.drivers import SimDriver
from intellinet.engine import SelfHealingEngine, run_showcase_demo
from intellinet.models import Status
from intellinet.sim.model import Network
from intellinet.sim.server import create_app


def test_engine_closed_loop_showcase_and_baseline_mode(tmp_path):
    # 1. End-to-end 4-fault showcase writes full trace to SQLite
    db_file = str(tmp_path / "demo.db")
    incidents = run_showcase_demo(db_file)
    assert len(incidents) == 4
    by_dev = {i["device"]: i for i in incidents}
    assert by_dev["sw1"]["status"] == Status.RESOLVED.value
    assert by_dev["sw1"]["resolution"] == "AUTO"
    assert by_dev["sw2"]["status"] == Status.RESOLVED.value
    assert by_dev["sw3"]["status"] == Status.RESOLVED.value
    assert by_dev["sw3"]["resolution"] == "APPROVED"
    # sw4 had unfixable priority overload -> verified failed -> auto-rolled back -> escalated!
    assert by_dev["sw4"]["status"] == Status.ESCALATED.value
    assert "auto-rollback" in by_dev["sw4"]["escalation_reason"]

    # 2. Baseline mode alerts without touching devices and tracks manual MTTR
    clock = VirtualClock(1_700_000_000.0)
    net = Network(clock.now)
    client = TestClient(create_app(net, clock))
    db = Database(":memory:", clock)
    settings = Settings(
        mode="baseline",
        llm_provider="rules",
        write_allowlist=["sw1"],
        thresholds=Thresholds(consecutive_polls=1),
    )
    engine = SelfHealingEngine(settings, db, SimDriver(write_allowlist=["sw1"], client=client), clock)
    net.inject("sw1", "HIGH_CPU", "DEBUG_ENABLED")
    clock.advance(10)
    engine.step()
    inc = db.all_incidents()[0]
    assert inc["status"] == Status.ALERTED.value
    assert inc["backup_id"] is None
    assert "ip packet detail" in net.devices["sw1"].debugs  # untouched!

    clock.advance(600)
    resolved = engine.resolve_baseline_manually(inc["id"], "engineer")
    assert resolved["status"] == Status.RESOLVED.value
    assert resolved["mttr_s"] == 600.0
