import json
from fastapi.testclient import TestClient

from intellinet.causes import ROOT_CAUSES
from intellinet.clock import VirtualClock
from intellinet.collector import TelemetryCollector
from intellinet.config import Settings, Thresholds
from intellinet.db import Database
from intellinet.detector import IssueDetector
from intellinet.diagnosis import Diagnoser
from intellinet.drivers import SimDriver
from intellinet.evidence import EvidenceCollector
from intellinet.mcp_server import NetworkTools
from intellinet.playbooks import CAUSE_TO_PLAYBOOK
from intellinet.sim.model import Network
from intellinet.sim.server import create_app


def make_diag_stack(llm_provider="rules", chat_fn=None):
    clock = VirtualClock(1_700_000_000.0)
    net = Network(clock.now)
    client = TestClient(create_app(net, clock))
    db = Database(":memory:", clock)
    driver = SimDriver(write_allowlist=["sw1", "sw2", "sw3", "sw4", "dist1"], client=client)
    tools = NetworkTools(driver, db)
    collector = TelemetryCollector(tools, db, clock)
    detector = IssueDetector(db, Thresholds(consecutive_polls=1))
    ev_collector = EvidenceCollector(tools, db)
    settings = Settings(llm_provider=llm_provider, llm_min_confidence=0.6)
    diagnoser = Diagnoser(settings, db, chat_fn=chat_fn)
    return net, clock, db, collector, detector, ev_collector, diagnoser


def test_evidence_and_rule_diagnosis_cover_all_ten_root_causes():
    for issue_type, causes in ROOT_CAUSES.items():
        for cause in causes:
            net, clock, db, collector, detector, ev_collector, diagnoser = make_diag_stack("rules")
            clock.advance(5)
            collector.poll_all()  # warm-up baseline
            net.inject("sw2", issue_type, cause)
            clock.advance(10)
            ids = detector.evaluate(collector.poll_all(), peers=collector.peer_map())
            assert len(ids) == 1, f"Detector missed {issue_type}/{cause}"
            inc = db.get_incident(ids[0])
            bundle = ev_collector.collect(inc)
            assert len(db.evidence_for(inc["id"])) >= 3
            res = diagnoser.diagnose(inc, bundle)
            assert res.root_cause_category == cause
            assert res.playbook_id == CAUSE_TO_PLAYBOOK[cause]


def test_llm_schema_enforcement_rejects_raw_cli_and_low_confidence_escalates():
    # 1. Valid structured LLM output is accepted
    def good_llm(system, user, schema):
        assert "PB_DISABLE_DEBUG" in schema["schema"]["properties"]["playbook_id"]["enum"]
        return json.dumps({
            "root_cause_category": "DEBUG_ENABLED",
            "root_cause_summary": "Packet debug left enabled on sw1 causing CPU spike.",
            "evidence_cited": ["IP packet debugging is on (detailed)"],
            "confidence": 0.91,
            "playbook_id": "PB_DISABLE_DEBUG",
            "target_interface": None,
        })

    net, clock, db, collector, detector, ev_collector, diagnoser = make_diag_stack("ollama", good_llm)
    net.inject("sw1", "HIGH_CPU", "DEBUG_ENABLED")
    clock.advance(10)
    iid = detector.evaluate(collector.poll_all(), peers=collector.peer_map())[0]
    inc = db.get_incident(iid)
    res = diagnoser.diagnose(inc, ev_collector.collect(inc))
    assert res.playbook_id == "PB_DISABLE_DEBUG"
    assert db.get_incident(iid)["diagnosis_source"] == "llm"

    # 2. Hallucinated raw CLI in playbook_id is rejected -> falls back cleanly to rules
    def hallucinating_llm(system, user, schema):
        return json.dumps({
            "root_cause_category": "DEBUG_ENABLED",
            "root_cause_summary": "Run undebug all directly",
            "evidence_cited": [],
            "confidence": 0.95,
            "playbook_id": "configure terminal; no debug all",
            "target_interface": None,
        })

    net2, clock2, db2, col2, det2, ev2, diag2 = make_diag_stack("ollama", hallucinating_llm)
    net2.inject("sw1", "HIGH_CPU", "DEBUG_ENABLED")
    clock2.advance(10)
    iid2 = det2.evaluate(col2.poll_all(), peers=col2.peer_map())[0]
    inc2 = db2.get_incident(iid2)
    res2 = diag2.diagnose(inc2, ev2.collect(inc2))
    assert res2.playbook_id == "PB_DISABLE_DEBUG"
    assert db2.get_incident(iid2)["diagnosis_source"] == "llm->rules"

    # 3. Low-confidence LLM output is overridden to PB_ESCALATE_ONLY
    def unsure_llm(system, user, schema):
        return json.dumps({
            "root_cause_category": "DEBUG_ENABLED",
            "root_cause_summary": "Might be debug, unsure.",
            "evidence_cited": [],
            "confidence": 0.35,
            "playbook_id": "PB_DISABLE_DEBUG",
            "target_interface": None,
        })

    net3, clock3, db3, col3, det3, ev3, diag3 = make_diag_stack("ollama", unsure_llm)
    net3.inject("sw1", "HIGH_CPU", "DEBUG_ENABLED")
    clock3.advance(10)
    iid3 = det3.evaluate(col3.poll_all(), peers=col3.peer_map())[0]
    inc3 = db3.get_incident(iid3)
    res3 = diag3.diagnose(inc3, ev3.collect(inc3))
    assert res3.playbook_id == "PB_ESCALATE_ONLY"
