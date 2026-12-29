from fastapi.testclient import TestClient

from intellinet.clock import VirtualClock
from intellinet.collector import TelemetryCollector
from intellinet.config import Thresholds
from intellinet.db import Database
from intellinet.detector import IssueDetector
from intellinet.drivers import SimDriver
from intellinet.mcp_server import NetworkTools
from intellinet.sim.model import Network
from intellinet.sim.server import create_app


def make_pipeline(consecutive_polls: int = 2):
    clock = VirtualClock(1_700_000_000.0)
    net = Network(clock.now)
    client = TestClient(create_app(net, clock))
    db = Database(":memory:", clock)
    driver = SimDriver(write_allowlist=["sw1", "sw2", "sw3", "sw4", "dist1"], client=client)
    tools = NetworkTools(driver, db)
    collector = TelemetryCollector(tools, db, clock)
    detector = IssueDetector(db, Thresholds(consecutive_polls=consecutive_polls))
    return net, clock, db, collector, detector


def poll_once(clock, collector, detector, dt: float = 10.0):
    clock.advance(dt)
    snaps = collector.poll_all()
    return detector.evaluate(snaps, peers=collector.peer_map())


def test_healthy_baseline_opens_zero_incidents():
    net, clock, db, collector, detector = make_pipeline(consecutive_polls=2)
    for _ in range(3):
        assert poll_once(clock, collector, detector) == []
    assert db.all_incidents() == []


def test_windowing_deduplication_and_all_four_issue_types():
    net, clock, db, collector, detector = make_pipeline(consecutive_polls=2)
    # Warm-up baseline poll so counter deltas start from healthy traffic
    assert poll_once(clock, collector, detector, dt=5.0) == []

    # Inject all 4 issue classes across different devices
    net.inject("sw1", "HIGH_CPU", "DEBUG_ENABLED")
    net.inject("sw2", "PACKET_LOSS", "DUPLEX_MISMATCH", "GigabitEthernet1/0/6")
    net.inject("sw3", "INTERFACE_FAILURE", "ADMIN_SHUTDOWN", "GigabitEthernet1/0/1")  # uplink to dist1!
    net.inject("sw4", "CONGESTION", "BULK_TRAFFIC_UNSHAPED", "GigabitEthernet1/0/1")

    # Poll 1 after fault: streak = 1 (< consecutive_polls=2), no tickets yet
    assert poll_once(clock, collector, detector, dt=10.0) == []

    # Poll 2 after fault: streak = 2 -> exactly 4 incidents opened!
    # Notice sw3 Gi1/0/1 ADMIN_SHUTDOWN does NOT open a spurious 5th ticket on dist1 Gi1/0/3!
    created = poll_once(clock, collector, detector, dt=10.0)
    assert len(created) == 4

    by_type = {inc["issue_type"]: inc for inc in db.all_incidents()}
    assert set(by_type) == {"HIGH_CPU", "PACKET_LOSS", "INTERFACE_FAILURE", "CONGESTION"}
    assert by_type["HIGH_CPU"]["device"] == "sw1"
    assert by_type["PACKET_LOSS"]["interface"] == "GigabitEthernet1/0/6"
    assert by_type["INTERFACE_FAILURE"]["device"] == "sw3"
    assert by_type["CONGESTION"]["device"] == "sw4"

    # Poll 3 while incidents remain active: de-duplicated (0 new tickets)
    assert poll_once(clock, collector, detector, dt=10.0) == []
