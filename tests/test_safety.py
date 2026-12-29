from fastapi.testclient import TestClient

from intellinet.clock import VirtualClock
from intellinet.collector import TelemetryCollector
from intellinet.config import Settings, Thresholds
from intellinet.db import Database
from intellinet.detector import IssueDetector
from intellinet.diagnosis import Diagnoser
from intellinet.drivers import SimDriver
from intellinet.evidence import EvidenceCollector
from intellinet.mcp_server import NetworkTools
from intellinet.models import Status
from intellinet.safety import SafetyCoordinator
from intellinet.sim.model import Network
from intellinet.sim.server import create_app


def make_safety_env(allowlist=("sw1", "sw2", "sw3", "sw4", "dist1")):
    clock = VirtualClock(1_700_000_000.0)
    net = Network(clock.now)
    client = TestClient(create_app(net, clock))
    db = Database(":memory:", clock)
    settings = Settings(
        llm_provider="rules",
        write_allowlist=list(allowlist),
        verify_wait_s=20.0,
        approval_timeout_s=300.0,
        thresholds=Thresholds(consecutive_polls=1),
    )
    driver = SimDriver(write_allowlist=list(allowlist), client=client)
    tools = NetworkTools(driver, db)
    collector = TelemetryCollector(tools, db, clock)
    detector = IssueDetector(db, settings.thresholds)
    evidence = EvidenceCollector(tools, db)
    diagnoser = Diagnoser(settings, db)
    safety = SafetyCoordinator(settings, db, tools, collector)
    # baseline warm-up poll
    clock.advance(5)
    collector.poll_all()
    return net, clock, db, collector, detector, evidence, diagnoser, safety


def detect_and_diagnose(clock, collector, detector, evidence, diagnoser):
    clock.advance(10)
    ids = detector.evaluate(collector.poll_all(), peers=collector.peer_map())
    assert len(ids) == 1
    inc = collector.db.get_incident(ids[0])
    bundle = evidence.collect(inc)
    diagnoser.diagnose(inc, bundle)
    return collector.db.get_incident(ids[0]), bundle


def test_low_risk_auto_remediation_verifies_and_resolves():
    net, clock, db, col, det, ev, diag, safety = make_safety_env()
    net.inject("sw2", "PACKET_LOSS", "DUPLEX_MISMATCH", "GigabitEthernet1/0/6")
    inc, bundle = detect_and_diagnose(clock, col, det, ev, diag)

    inc = safety.gate_and_act(inc, bundle)
    assert inc["risk"] == "LOW"
    assert inc["status"] == Status.VERIFYING.value
    assert inc["backup_id"] is not None

    # Before verify_wait_s (20s), verify_if_due does not prematurely close
    clock.advance(10)
    assert safety.verify_if_due(inc["id"])["status"] == Status.VERIFYING.value

    # At 20s, fresh telemetry shows 0 new errors -> RESOLVED
    clock.advance(10)
    done = safety.verify_if_due(inc["id"])
    assert done["status"] == Status.RESOLVED.value
    assert done["resolution"] == "AUTO"
    assert done["mttr_s"] == 20.0


def test_high_risk_uplink_promotion_and_one_tap_approval_and_timeout():
    net, clock, db, col, det, ev, diag, safety = make_safety_env()
    # Admin shutdown on an inter-switch UPLINK (Gi1/0/1 -> dist1) promotes PB_INTF_NO_SHUT from LOW to HIGH!
    net.inject("sw1", "INTERFACE_FAILURE", "ADMIN_SHUTDOWN", "GigabitEthernet1/0/1")
    inc, bundle = detect_and_diagnose(clock, col, det, ev, diag)

    gated = safety.gate_and_act(inc, bundle)
    assert gated["risk"] == "HIGH"
    assert gated["status"] == Status.AWAITING_APPROVAL.value
    assert any(o["kind"] == "APPROVAL_REQUEST" for o in db.unsent())

    # Operator clicks Approve
    db.decide_approval(inc["id"], "APPROVED", "operator_tarang", "discord")
    after_app = safety.check_approval(inc["id"])
    assert after_app["status"] == Status.VERIFYING.value

    clock.advance(20)
    resolved = safety.verify_if_due(inc["id"])
    assert resolved["status"] == Status.RESOLVED.value
    assert resolved["resolution"] == "APPROVED"

    # Second high-risk incident where operator does NOT respond -> expires & escalates
    net.inject("sw3", "HIGH_CPU", "CONTROL_PLANE_FLOOD")
    inc2, bundle2 = detect_and_diagnose(clock, col, det, ev, diag)
    safety.gate_and_act(inc2, bundle2)
    clock.advance(305)
    expired = safety.check_approval(inc2["id"])
    assert expired["status"] == Status.ESCALATED.value
    assert "timed out" in expired["escalation_reason"]


def test_failed_fix_triggers_auto_rollback_and_human_escalation():
    net, clock, db, col, det, ev, diag, safety = make_safety_env()
    # Congestion where EVEN priority/default traffic (1100 Mbps) exceeds the 1 Gbps port:
    # applying INTELLINET-SHAPE-BULK shapes bulk traffic, but output drops continue!
    net.inject(
        "sw4", "CONGESTION", "BULK_TRAFFIC_UNSHAPED", "GigabitEthernet1/0/1",
        params={"bulk_mbps": 400, "priority_overload": True, "base_out_mbps": 1100},
    )
    inc, bundle = detect_and_diagnose(clock, col, det, ev, diag)
    acting = safety.gate_and_act(inc, bundle)
    assert acting["status"] == Status.VERIFYING.value
    assert net.devices["sw4"].ifaces["GigabitEthernet1/0/1"].policy_out == "INTELLINET-SHAPE-BULK"

    # After 20s stabilization, fresh telemetry still sees output drops -> AUTO ROLLBACK + ESCALATE!
    clock.advance(20)
    final = safety.verify_if_due(inc["id"])
    assert final["status"] == Status.ESCALATED.value
    assert "auto-rollback executed (hash_verified=True)" in final["escalation_reason"]
    # Confirm configure replace removed the ineffective service-policy from running-config!
    assert net.devices["sw4"].ifaces["GigabitEthernet1/0/1"].policy_out is None


def test_unfixable_physical_fault_escalates_without_touching_device():
    net, clock, db, col, det, ev, diag, safety = make_safety_env()
    net.inject("sw2", "INTERFACE_FAILURE", "PHYSICAL_LINK_DOWN", "GigabitEthernet1/0/8")
    inc, bundle = detect_and_diagnose(clock, col, det, ev, diag)
    out = safety.gate_and_act(inc, bundle)
    assert out["status"] == Status.ESCALATED.value
    assert out["backup_id"] is None

    # Operator cannot close an escalated fault while fresh telemetry still shows it broken
    ok_before, _ = safety.resolve_escalated(inc["id"], "operator", "dashboard")
    assert ok_before is False
    assert db.incident(inc["id"])["status"] == Status.ESCALATED.value

    # Once operator repairs the physical fault, fresh telemetry confirms recovery -> RESOLVED
    net.clear_fault("sw2", "INTERFACE_FAILURE", "GigabitEthernet1/0/8")
    ok_after, resolved = safety.resolve_escalated(inc["id"], "operator", "dashboard")
    assert ok_after is True
    assert resolved["status"] == Status.RESOLVED.value
    assert resolved["resolution"] == "MANUAL"

