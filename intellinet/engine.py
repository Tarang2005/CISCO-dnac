"""Intelli-Net Self-Healing Engine (Slide 8 Orchestrator).

Drives the closed loop:
  Monitor -> Detect -> Collect Evidence -> Diagnose -> Risk Gate ->
  Backup -> Execute Playbook -> Verify Fresh Telemetry -> Resolve / Rollback & Escalate

Also supports `mode="baseline"` (monitoring + RCA + alert only, no automated
changes) so the evaluation harness can measure Intelli-Net against the minor
project's monitoring-only baseline on identical faults.

Usage:
  python -m intellinet.engine             # continuous polling loop
  python -m intellinet.engine --once      # single poll + pipeline pass
  python -m intellinet.engine --demo      # run an end-to-end showcase on the in-process simulator
"""
from __future__ import annotations

import argparse
import logging
import signal
import threading
import uuid
import json
from fastapi.testclient import TestClient

from .clock import Clock, VirtualClock
from .collector import DeviceSnapshot, TelemetryCollector
from .config import Settings
from .db import Database
from .detector import IssueDetector
from .diagnosis import Diagnoser
from .discord_bot import flush_outbox_via_webhook
from .drivers import NetworkDriver, SimDriver, build_driver
from .evidence import EvidenceCollector
from .mcp_server import NetworkTools
from .models import ACTIVE_STATUSES, IssueType, Status
from .safety import SafetyCoordinator
from .ops import heartbeat, configure_logging, cycle_id

log = logging.getLogger("intellinet.engine")


class SelfHealingEngine:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        driver: NetworkDriver,
        clock: Clock | None = None,
        chat_fn=None,
    ):
        self.settings = settings
        self.db = db
        self.clock = clock or db.clock
        self.driver = driver
        self.tools = NetworkTools(driver, db)
        self.collector = TelemetryCollector(self.tools, db, self.clock)
        self.detector = IssueDetector(db, settings.thresholds, mode=settings.mode)
        self.evidence = EvidenceCollector(self.tools, db)
        self.diagnoser = Diagnoser(settings, db, chat_fn=chat_fn)
        self.safety = SafetyCoordinator(settings, db, self.tools, self.collector)

    def step(
        self,
        fault_hints: dict[tuple[str, str, str | None], tuple[float, str]] | None = None,
    ) -> dict:
        """Run one complete monitor-detect-diagnose-act-verify pass."""
        cycle_id.set(uuid.uuid4().hex)
        try:
            snaps = self.collector.poll_all()
            if not snaps:
                raise ValueError("No telemetry returned")
        except Exception:
            self.verify_due()
            raise
        if self.settings.mode == "baseline":
            opened = self._detect_legacy_baseline(snaps, fault_hints or {})
        else:
            opened = self.detector.evaluate(
                snaps, peers=self.collector.peer_map(), fault_hints=fault_hints
            )

        # 1. Process newly opened incidents
        for inc in self.db.incidents_with_status(Status.OPEN.value):
            if inc["mode"] != self.settings.mode:
                continue
            try:
                bundle = self.evidence.collect(inc)
                diag = self.diagnoser.diagnose(inc, bundle)
            except Exception as exc:
                self.safety.escalate(inc["id"], f"Evidence or diagnosis unavailable ({type(exc).__name__})")
                continue
            if self.settings.mode == "baseline":
                self.db.update_incident(inc["id"], status=Status.ALERTED.value)
                self.db.enqueue("ALERT", inc["id"], {
                    "incident_id": inc["id"],
                    "device": inc["device"],
                    "issue_type": inc["issue_type"],
                    "interface": inc["interface"],
                    "root_cause": diag.root_cause_summary,
                })
                self.db.audit("alert", "ENGINE", "baseline_alert_only", incident_id=inc["id"])
            else:
                self.safety.gate_and_act(self.db.incident(inc["id"]), bundle)

        # 2. Advance high-risk incidents waiting on operator approval
        for inc in self.db.incidents_with_status(Status.AWAITING_APPROVAL.value):
            if inc["mode"] == self.settings.mode == "closed_loop":
                self.safety.check_approval(inc["id"])

        self.verify_due()

        # 4. Deliver webhook alerts if no interactive Discord bot token is configured
        if self.settings.discord_webhook_url and not self.settings.discord_bot_token:
            try:
                flush_outbox_via_webhook(self.db, self.settings.discord_webhook_url)
            except Exception as e:  # pragma: no cover
                log.warning("Webhook delivery error: %s", type(e).__name__)

        return {
            "ts": self.clock.now(),
            "devices_polled": len(snaps),
            "opened": opened,
            "active": len(
                self.db.incidents_with_status(
                    Status.OPEN.value,
                    Status.DIAGNOSED.value,
                    Status.AWAITING_APPROVAL.value,
                    Status.REMEDIATING.value,
                    Status.VERIFYING.value,
                    Status.ALERTED.value,
                )
            ),
        }

    def verify_due(self) -> None:
        for inc in self.db.incidents_with_status(Status.VERIFYING.value):
            if inc["mode"] == self.settings.mode == "closed_loop":
                self.safety.verify_if_due(inc["id"])

    def _detect_legacy_baseline(
        self,
        snaps: dict[str, DeviceSnapshot],
        fault_hints: dict[tuple[str, str, str | None], tuple[float, str]],
    ) -> list[int]:
        """Minor-project threshold rule (`poller.py`: overallHealth <= 30 or unreachable)."""
        opened: list[int] = []
        for dev_name, snap in snaps.items():
            unhealthy = (snap.overall_health <= 30) or (snap.reachability != "REACHABLE")
            if not unhealthy:
                continue
            # Match whichever hint applies to this device, else infer HIGH_CPU / INTERFACE_FAILURE
            hint_entry = next(
                ((k, v) for k, v in fault_hints.items() if k[0] == dev_name),
                None,
            )
            issue_type = hint_entry[0][1] if hint_entry else (
                IssueType.HIGH_CPU.value if snap.cpu_pct >= 80 else IssueType.INTERFACE_FAILURE.value
            )
            iface = hint_entry[0][2] if hint_entry else None
            inj_at, truth = hint_entry[1] if hint_entry else (None, None)
            if self.db.active_incident(dev_name, issue_type, iface):
                continue
            iid = self.db.create_incident(
                device=dev_name,
                ip=snap.ip,
                issue_type=issue_type,
                interface=iface,
                status=Status.OPEN.value,
                trigger={"overall_health": snap.overall_health, "cpu_pct": snap.cpu_pct},
                detected_at=snap.ts,
                mode="baseline",
                fault_injected_at=inj_at,
                ground_truth_cause=truth,
            )
            opened.append(iid)
        return opened

    def resolve_baseline_manually(self, incident_id: int, operator: str = "engineer") -> dict:
        inc = self.db.incident(incident_id)
        if inc["mode"] != "baseline" or inc["status"] != "ALERTED":
            raise ValueError("Only baseline alerts may be manually closed")
        now = self.clock.now()
        mttr_s = round(now - inc["detected_at"], 2)
        self.db.update_incident(
            incident_id,
            status=Status.RESOLVED.value,
            closed_at=now,
            mttr_s=mttr_s,
            resolution="MANUAL",
        )
        self.db.audit("resolve", "OPERATOR", "manual_baseline_resolved", incident_id=incident_id,
                      detail={"by": operator, "mttr_s": mttr_s})
        return self.db.incident(incident_id)

    def run_forever(self, stop: threading.Event | None = None) -> None:
        stop = stop or threading.Event()
        log.info("engine.start target=%s mode=%s", self.settings.target_mode, self.settings.mode)
        while not stop.is_set():
            try:
                self.step()
                heartbeat(self.db, "ready")
                log.info("cycle.complete")
            except Exception as exc:
                heartbeat(self.db, "degraded")
                log.error("cycle.failed %s", type(exc).__name__)
            stop.wait(self.settings.poll_interval_s)


def run_showcase_demo(db_path: str) -> list[dict]:
    """Populate `db_path` with a live multi-fault closed-loop run on the simulator."""
    from .sim.model import Network
    from .sim.server import create_app

    clock = VirtualClock()
    net = Network(clock.now)
    client = TestClient(create_app(net, clock))
    settings = Settings(llm_provider="rules", db_path=db_path)
    settings.mode = "closed_loop"
    settings.write_allowlist = ["sw1", "sw2", "sw3", "sw4", "dist1"]
    db = Database(db_path, clock)
    db.bind("sim", "closed_loop", "embedded")
    if db.incidents_with_status(*ACTIVE_STATUSES):
        raise ValueError("Showcase requires no pending incidents")
    driver = SimDriver(write_allowlist=settings.write_allowlist, client=client)
    engine = SelfHealingEngine(settings, db, driver, clock)

    try:
        return run_showcase(engine, net, clock)
    finally:
        db.close()
        client.close()


def run_showcase(engine: SelfHealingEngine, net, clock: VirtualClock, *,
                 scripted_approval: bool = True) -> list[dict]:
    db, settings = engine.db, engine.settings
    if (settings.target_mode != "sim" or settings.mode != "closed_loop"
            or not isinstance(engine.driver, SimDriver) or not isinstance(clock, VirtualClock)
            or db.incidents_with_status(*ACTIVE_STATUSES)):
        raise ValueError("Showcase requires an idle embedded simulation")
    previous = db.one("SELECT MAX(id) AS last_id FROM incidents") or {}
    last_id = previous.get("last_id") or 0
    # Warm-up baseline poll
    clock.advance(5)
    engine.step()

    scenarios = [
        ("sw1", "HIGH_CPU", "DEBUG_ENABLED", None, {}),
        ("sw2", "PACKET_LOSS", "DUPLEX_MISMATCH", "GigabitEthernet1/0/6", {}),
        ("sw3", "INTERFACE_FAILURE", "ADMIN_SHUTDOWN", "GigabitEthernet1/0/1", {}),  # HIGH risk uplink
        ("sw4", "CONGESTION", "BULK_TRAFFIC_UNSHAPED", "GigabitEthernet1/0/1",
         {"bulk_mbps": 400, "priority_overload": True, "base_out_mbps": 1100}),     # Fails verify -> Rollback!
    ]

    hints = {}
    for dev, itype, cause, iface, params in scenarios:
        f = net.inject(dev, itype, cause, iface, params)
        hints[(dev, itype, f.interface)] = (f.injected_at, cause)

    # Two polls trigger windowed detection (consecutive_polls=2)
    for _ in range(settings.thresholds.consecutive_polls):
        clock.advance(settings.poll_interval_s)
        engine.step(fault_hints=hints)

    # The interactive dashboard leaves this decision to the operator.
    clock.advance(12)
    for inc in db.incidents_with_status(Status.AWAITING_APPROVAL.value):
        if scripted_approval and inc["id"] > last_id and inc["device"] == "sw3":
            db.decide_approval(inc["id"], "APPROVED", "scripted operator", "demo")
    engine.step()

    # Advance past verify_wait_s so both low-risk and approved fixes verify (and sw4 rolls back)
    clock.advance(settings.verify_wait_s + 2)
    engine.step()
    result = [i for i in db.all_incidents() if i["id"] > last_id]
    return result


def main() -> None:  # pragma: no cover
    configure_logging()
    parser = argparse.ArgumentParser(description="Intelli-Net Closed-Loop Self-Healing Engine")
    parser.add_argument("--once", action="store_true", help="Run a single poll/pipeline step and exit")
    parser.add_argument("--demo", action="store_true", help="Run an in-process simulated showcase into DB")
    args = parser.parse_args()

    try:
        settings = Settings.from_env()
    except ValueError as exc:
        parser.error(str(exc))
    if args.demo:
        rows = run_showcase_demo(settings.db_path)
        for r in rows:
            duration = f"{r['mttr_s']}s" if r["mttr_s"] is not None else "unresolved"
            print(
                f"#{r['id']} | {r['device']} | {r['issue_type']} | cause={r['root_cause_category']} "
                f"| pb={r['playbook_id']} | status={r['status']} | mttr={duration}"
            )
        return

    db = Database(settings.db_path)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    driver = None
    try:
        db.bind(settings.target_mode, settings.mode, "service")
        driver = build_driver(settings)
        heartbeat(db, "starting")
        engine = SelfHealingEngine(settings, db, driver)
        for row in db.incidents_with_status("REMEDIATING", "ROLLED_BACK", "DIAGNOSED"):
            engine.safety.escalate(row["id"], "Interrupted cycle. Inspect device and backup before retrying.")
        if args.once:
            print(json.dumps(engine.step()))
        else:
            engine.run_forever(stop)
    except Exception as exc:
        log.error("startup_or_poll.failed %s", type(exc).__name__)
        raise SystemExit(1) from None
    finally:
        if driver:
            driver.close()
            heartbeat(db, "stopped")
        db.close()
        log.info("engine.stopped")


if __name__ == "__main__":  # pragma: no cover
    main()
