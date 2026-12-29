"""Intelli-Net Streamlit NOC Dashboard.

Interactive Network Operations Center for the Safety-Guarded, Closed-Loop
Self-Healing Network System:
  - Live Fault Injection & Step-by-Step Closed-Loop Execution (in simulator mode)
  - One-Tap Operator Approval / Rejection for High-Risk Fixes (auto-advances engine)
  - Node Health Matrix, CPU Telemetry Trends & Provisioned Interface Counters
  - 8-Stage Visual Closed-Loop Pipeline Stepper, CLI Evidence, Flash Backup & Verification
  - Comparative Benchmark Charts (Monitoring-Only Baseline vs Intelli-Net Closed-Loop)
  - Filterable Guardrail Audit Log
"""
from __future__ import annotations

import json
import os
import secrets
import threading
from html import escape
import httpx
from intellinet.dashboard_runtime import LiveRuntime, ServiceRuntime
from datetime import datetime, timezone
from typing import Any

import pandas as pd
import streamlit as st
from fastapi.testclient import TestClient
from intellinet import dashboard_component
from intellinet.dashboard_data import SIM_DEVICES

from intellinet.clock import VirtualClock
from intellinet.config import Settings
from intellinet.db import Database
from intellinet.drivers import SimDriver
from intellinet.engine import SelfHealingEngine, run_showcase
from intellinet.ops import health as service_health, metrics
from intellinet.playbooks import PLAYBOOKS
from intellinet.validation import redact
from intellinet.eval import BENCHMARK_SCENARIOS, run_benchmark
from intellinet.models import ACTIVE_STATUSES, Status
from intellinet.sim.model import Network
from intellinet.sim.server import create_app

st.set_page_config(page_title="Intelli-Net · Network operations", layout="wide",
                   page_icon=":material/lan:", initial_sidebar_state="collapsed")

st.markdown(
    """
    <style>
    [data-testid="stMainBlockContainer"] {max-width: 1340px; padding: 3.5rem 2rem 2rem;}
    @media (max-width:760px) {
        [data-testid="stMainBlockContainer"] {padding-inline:0.55rem;}
    }
    [data-testid="stHeader"] {height: 3rem;}
    .service-strip {display: flex; gap: 22px; flex-wrap: wrap; padding: 10px 0;
                    border-block: 1px solid #30363d; margin-bottom: 10px; font-size: 14px;}
    .service-strip strong {color: #64d7c7;}
    .service-strip .bad {color: #ff927b;}
    .node-card {
        background: #161b22;
        border: 1px solid #30363d;
        border-radius: 10px;
        padding: 14px 16px;
        margin-bottom: 8px;
    }
    .node-ok   { border-top: 4px solid #2ea043; }
    .node-warn { border-top: 4px solid #d29922; }
    .node-crit { border-top: 4px solid #f85149; background: #1f1418; }
    .node-title { font-size: 16px; font-weight: 700; margin: 0 0 4px 0; color: #f0f6fc; }
    .node-sub   { font-size: 12px; color: #8b949e; margin: 0 0 10px 0; }
    .node-stat  { font-size: 13px; color: #c9d1d9; margin: 2px 0; }
    .badge {
        display: inline-block;
        padding: 2px 8px;
        border-radius: 12px;
        font-size: 11px;
        font-weight: 600;
    }
    .b-ok   { background: rgba(46, 160, 67, 0.2); color: #3fb950; }
    .b-warn { background: rgba(210, 153, 34, 0.2); color: #e3b341; }
    .b-crit { background: rgba(248, 81, 73, 0.2); color: #ff7b72; }
    .inc-card {
        background-color: #161b22;
        border: 1px solid #30363d;
        border-left: 6px solid #58a6ff;
        padding: 16px 20px;
        border-radius: 10px;
        margin: 10px 0 16px 0;
    }
    .pipe-wrap {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        margin: 10px 0 16px 0;
    }
    .pipe-step {
        flex: 1;
        min-width: 105px;
        text-align: center;
        padding: 8px 6px;
        border-radius: 8px;
        font-size: 12px;
        font-weight: 600;
        border: 1px solid #30363d;
        background: #0d1117;
        color: #8b949e;
    }
    .ps-done { background: rgba(46, 160, 67, 0.18); border-color: #2ea043; color: #3fb950; }
    .ps-wait { background: rgba(210, 153, 34, 0.22); border-color: #d29922; color: #e3b341; }
    .ps-fail { background: rgba(248, 81, 73, 0.20); border-color: #f85149; color: #ff7b72; }
    </style>
    """,
    unsafe_allow_html=True,
)


# ─── FAULT CATALOGUE FOR INTERACTIVE INJECTION ────────────────────────────────
FAULT_PRESETS: dict[str, dict[str, Any]] = {
    "High CPU — Debug Left On (Low Risk → Auto-Fix)": {
        "issue_type": "HIGH_CPU", "cause": "DEBUG_ENABLED", "interface": None, "params": {},
    },
    "High CPU — ARP Punt Flood (High Risk → Needs Approval)": {
        "issue_type": "HIGH_CPU", "cause": "CONTROL_PLANE_FLOOD", "interface": None, "params": {},
    },
    "High CPU — Runaway SNMP Daemon (Unfixable → Escalates)": {
        "issue_type": "HIGH_CPU", "cause": "RUNAWAY_PROCESS", "interface": None, "params": {},
    },
    "Packet Loss — Duplex Mismatch Gi1/0/6 (Low Risk → Auto-Fix)": {
        "issue_type": "PACKET_LOSS", "cause": "DUPLEX_MISMATCH", "interface": "GigabitEthernet1/0/6", "params": {},
    },
    "Packet Loss — Bad Cable CRC Errors Gi1/0/5 (Physical → Escalates)": {
        "issue_type": "PACKET_LOSS", "cause": "PHYSICAL_MEDIA_ERRORS", "interface": "GigabitEthernet1/0/5", "params": {},
    },
    "Interface Down — Access Port Shut Gi1/0/5 (Low Risk → Auto-Fix)": {
        "issue_type": "INTERFACE_FAILURE", "cause": "ADMIN_SHUTDOWN", "interface": "GigabitEthernet1/0/5", "params": {},
    },
    "Interface Down — Uplink Trunk Shut Gi1/0/1 (High Risk → Needs Approval)": {
        "issue_type": "INTERFACE_FAILURE", "cause": "ADMIN_SHUTDOWN", "interface": "GigabitEthernet1/0/1", "params": {},
    },
    "Interface Down — BPDU Guard Err-Disabled Gi1/0/7 (High Risk → Needs Approval)": {
        "issue_type": "INTERFACE_FAILURE", "cause": "ERR_DISABLED", "interface": "GigabitEthernet1/0/7", "params": {},
    },
    "Interface Down — Persistent STP Loop Gi1/0/7 (Fails Verify → Auto-Rollback!)": {
        "issue_type": "INTERFACE_FAILURE", "cause": "ERR_DISABLED", "interface": "GigabitEthernet1/0/7",
        "params": {"persistent": True},
    },
    "Interface Down — Unplugged Cable Gi1/0/8 (Physical → Escalates)": {
        "issue_type": "INTERFACE_FAILURE", "cause": "PHYSICAL_LINK_DOWN", "interface": "GigabitEthernet1/0/8", "params": {},
    },
    "Congestion — Unshaped Bulk Traffic Gi1/0/1 (Low Risk → Auto-Fix)": {
        "issue_type": "CONGESTION", "cause": "BULK_TRAFFIC_UNSHAPED", "interface": "GigabitEthernet1/0/1", "params": {},
    },
    "Congestion — Port Throttled 100Mb/s Gi1/0/1 (High Risk → Needs Approval)": {
        "issue_type": "CONGESTION", "cause": "SPEED_MISCONFIG", "interface": "GigabitEthernet1/0/1", "params": {},
    },
    "Congestion — Priority Overload Gi1/0/1 (Fails Verify → Auto-Rollback!)": {
        "issue_type": "CONGESTION", "cause": "BULK_TRAFFIC_UNSHAPED", "interface": "GigabitEthernet1/0/1",
        "params": {"bulk_mbps": 400, "priority_overload": True, "base_out_mbps": 1100},
    },
}


def _probe_llm(settings: Settings) -> str:
    if settings.llm_provider == "rules":
        return "rules"
    try:
        httpx.get(f"{settings.llm_base_url.rstrip('/')}/models", timeout=0.4)
        return settings.llm_provider
    except Exception:
        return "rules"


@st.cache_resource(show_spinner="Starting the network and collecting telemetry…")
def get_runtime(db_path: str, target: str, mode: str, runtime: str) -> LiveRuntime | ServiceRuntime:
    settings = Settings.from_env()
    if runtime == "service":
        store = Database(db_path)
        store.bind(target, mode, runtime)
        return ServiceRuntime(settings, store, store.clock)

    if target != "sim":
        raise ValueError("An embedded dashboard requires simulation")
    if "WRITE_ALLOWLIST" not in os.environ:
        settings.write_allowlist = ["sw1", "sw2", "sw3", "sw4", "dist1"]
    settings.llm_provider = _probe_llm(settings)
    settings.discord_bot_token = settings.discord_webhook_url = ""
    clock = VirtualClock()
    store = Database(db_path, clock)
    store.bind("sim", mode, runtime)
    row = store.one("SELECT MAX(ts) AS m FROM telemetry_samples")
    if row and row.get("m") and float(row["m"]) >= clock.now():
        clock.advance(float(row["m"]) - clock.now() + 5.0)

    net = Network(clock.now)
    client = TestClient(create_app(net, clock))
    driver = SimDriver(write_allowlist=settings.write_allowlist, client=client)
    engine = SelfHealingEngine(settings, store, driver, clock)
    # Restarting the in-memory simulator loses flash and device state.
    for ticket in store.incidents_with_status(*ACTIVE_STATUSES):
        if ticket["status"] != "ALERTED":
            store.decide_approval(ticket["id"], "EXPIRED", "restart", "engine")
            engine.safety.escalate(ticket["id"], "Simulator restarted. Previous state cannot be verified.")
    clock.advance(5)
    engine.step()
    if (os.getenv("INTELLINET_PANEL_DEMO") == "1" and mode == "closed_loop"
            and not store.one("SELECT id FROM incidents LIMIT 1") and not row.get("m")):
        run_showcase(engine, net, clock, scripted_approval=False)
    return LiveRuntime(settings, clock, store, net, engine, threading.RLock())


def fmt_ts(ts: float | None) -> str:
    if not ts:
        return "—"
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%H:%M:%S UTC")


def safe_json(val: Any) -> Any:
    if isinstance(val, str) and val:
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return val
    return val


def render_pipeline_stepper(inc: dict) -> str:
    approval = db.latest_approval(inc["id"])
    result = safe_json(inc.get("verify_result")) or {}
    rollback = result.get("rollback", {})
    decision = approval["decision"] if approval else ("Auto" if inc["risk"] == "LOW" else "Approval")
    state = inc["status"]
    checks = [
        ("Detected", True),
        ("Evidence", bool(db.evidence_for(inc["id"]))),
        ("Diagnosis", inc["diagnosed_at"] is not None),
        ("Risk " + (inc["risk"] or ""), bool(inc["risk"])),
        (decision, decision in ("APPROVED", "Auto")),
        ("Backup", bool(inc["backup_id"])),
        ("Playbook", inc["remediated_at"] is not None),
        ("Verification", result.get("passed") is True),
        ("Rollback", rollback.get("hash_verified") is True),
        (state.replace("_", " ").title(), state == "RESOLVED"),
    ]
    steps = [(escape(label), "ps-done" if done else "") for label, done in checks]
    if decision in ("EXPIRED", "REJECTED", "PENDING"):
        steps[4] = (decision, "ps-wait" if decision == "PENDING" else "ps-fail")
    if result.get("passed") is False:
        steps[7] = ("Verify failed", "ps-fail")
    if rollback and not rollback.get("hash_verified"):
        steps[8] = ("Rollback unverified", "ps-fail")
    if state == "ESCALATED":
        steps[-1] = ("Escalated", "ps-fail")
    elif state != "RESOLVED":
        steps[-1] = (steps[-1][0], "ps-wait")
    boxes = "".join(f'<div class="pipe-step {cls}">{label}</div>' for label, cls in steps)
    return f'<div class="pipe-wrap">{boxes}</div>'


# ─── INITIALIZE RUNTIME ───────────────────────────────────────────────────────
try:
    base_settings = Settings.from_env()
    rt = get_runtime(base_settings.db_path, base_settings.target_mode, base_settings.mode,
                     base_settings.dashboard_runtime)
except (ValueError, OSError) as exc:
    st.error(f"Dashboard startup stopped. {exc}")
    st.stop()
db = rt.db
simulation = rt.settings.target_mode == "sim"


def inject_and_run_closed_loop(device: str, preset_label: str, pause_at_verify: bool) -> str:
    preset = FAULT_PRESETS[preset_label]
    if not simulation or device not in SIM_DEVICES:
        raise ValueError("Simulation only")
    iface = preset["interface"]
    if device == "dist1" and iface and iface.endswith(("/5", "/6", "/7", "/8")):
        iface = "GigabitEthernet1/0/1"
    if isinstance(rt, ServiceRuntime):
        auth = (rt.settings.sim_username, rt.settings.sim_password) if rt.settings.sim_username else None
        response = httpx.post(rt.settings.sim_base_url.rstrip("/") + "/sim/faults",
                              json={**preset, "device": device, "interface": iface},
                              timeout=rt.settings.http_timeout_s, auth=auth)
        response.raise_for_status()
        return "Fault injected. Refresh after two engine polls to see detection."

    with rt.lock:
        rt.clock.advance(5)
        rt.engine.step()
        rt.clock.advance(rt.settings.poll_interval_s / 2)
        fault = rt.net.inject(device, preset["issue_type"], preset["cause"], iface, dict(preset["params"]))
        port = None if fault.issue_type == "HIGH_CPU" else fault.interface
        hints = {(device, fault.issue_type, port): (fault.injected_at, fault.cause)}
        opened = []
        for idx in range(rt.settings.thresholds.consecutive_polls):
            rt.clock.advance(rt.settings.poll_interval_s / 2 if idx == 0 else rt.settings.poll_interval_s)
            opened.extend(rt.engine.step(fault_hints=hints)["opened"])
        matches = [db.incident(iid) for iid in opened if db.incident(iid)["device"] == device]
        if not matches:
            return "No new ticket on this device. Check existing incidents, held faults and thresholds."
        inc = matches[0]
        st.session_state.network_selected = inc["id"]
        st.session_state.pop("network_device", None)
        if inc["status"] == Status.VERIFYING.value and not pause_at_verify:
            rt.clock.advance(rt.settings.verify_wait_s + 1)
            rt.engine.step()
            inc = db.incident(inc["id"])

    return f"Incident #{inc['id']} on {device}: {inc['status']}"


def process_operator_decision(incident_id: int, decision: str, pause_at_verify: bool) -> None:
    inc = db.incident(incident_id)
    if (not authorized or rt.settings.mode != "closed_loop" or decision not in {"APPROVED", "REJECTED"}
            or not inc or inc["status"] != "AWAITING_APPROVAL"):
        return
    actor = "local simulator operator" if simulation else "authenticated dashboard operator"
    if not db.decide_approval(incident_id, decision, actor, "dashboard"):
        st.warning("Approval expired or another operator already responded.")
    if isinstance(rt, LiveRuntime):
        with rt.lock:
            rt.clock.advance(2)
            rt.engine.step()
            inc = db.incident(incident_id)
            if inc["status"] == Status.VERIFYING.value and not pause_at_verify:
                rt.clock.advance(rt.settings.verify_wait_s + 1)
                rt.engine.step()


def resolve_simulated_escalation(incident_id: int) -> str:
    inc = db.incident(incident_id)
    if not simulation or not authorized or inc["status"] != Status.ESCALATED.value:
        return "Only escalated simulated incidents can be resolved here."
    if isinstance(rt, LiveRuntime):
        with rt.lock:
            rt.net.clear_fault(inc["device"], inc["issue_type"], inc["interface"])
            ok, res = rt.engine.safety.resolve_escalated(
                incident_id, "local simulator operator", "dashboard"
            )
            rt.engine.step()
        return f"Incident #{incident_id} resolved after fresh telemetry check." if ok else str(res.get("reason"))

    from intellinet.collector import TelemetryCollector
    from intellinet.mcp_server import NetworkTools
    from intellinet.safety import SafetyCoordinator

    auth = (rt.settings.sim_username, rt.settings.sim_password) if rt.settings.sim_username else None
    r = httpx.post(
        rt.settings.sim_base_url.rstrip("/") + "/sim/faults/clear",
        json={"device": inc["device"], "issue_type": inc["issue_type"], "interface": inc["interface"]},
        timeout=rt.settings.http_timeout_s,
        auth=auth,
    )
    r.raise_for_status()
    drv = SimDriver(
        base_url=rt.settings.sim_base_url,
        username=rt.settings.sim_username,
        password=rt.settings.sim_password,
        write_allowlist=rt.settings.write_allowlist,
    )
    try:
        tools = NetworkTools(drv, db)
        collector = TelemetryCollector(tools, db, rt.clock)
        safety = SafetyCoordinator(rt.settings, db, tools, collector)
        ok, res = safety.resolve_escalated(incident_id, "local simulator operator", "dashboard")
    finally:
        drv.close()
    return f"Incident #{incident_id} resolved after fresh telemetry check." if ok else str(res.get("reason"))


def reset_everything() -> None:
    if not isinstance(rt, LiveRuntime):
        raise ValueError("Embedded simulation only")
    with db.tx() as cur:
        for tbl in ("incidents", "telemetry_samples", "evidence", "config_backups",
                    "approvals", "outbox", "audit_log", "fault_holds", "approval_scope"):
            cur.execute(f"DELETE FROM {tbl}")
    rt.net.reset()
    rt.engine.collector._prev.clear()
    rt.engine.detector._streaks.clear()
    rt.engine.detector._seen_up.clear()
    rt.clock.advance(5.0)
    rt.engine.step()


def handle_network_event(event):
    """Treat the browser as untrusted. Resolve every target on the server."""
    if not isinstance(event, dict) or not isinstance(event.get("action"), str):
        return
    state = st.session_state
    action, iid = event["action"], event.get("id")
    if action in ("home", "audit", "benchmark", "evidence", "replay", "telemetry", "refresh"):
        if action != "refresh":
            state.network_page = action
        if action in ("replay", "evidence") and type(iid) is int:
            state.network_selected = iid
            state.pop("network_device", None)
    elif action.startswith("case-") or action.startswith("node-"):
        kind, _, number = action.partition("-")
        if not number.isdecimal() or len(number) > 16:
            return
        index = int(number)
        if kind == "case" and db.incident(index):
            state.network_selected = index
            state.pop("network_device", None)
        if kind == "node":
            names = SIM_DEVICES if simulation else sorted(s["device"] for s in db.latest_samples())
            if index < len(names):
                state.network_device = names[index].upper()
    elif simulation and action == "faults":
        state.network_page = "faults"
    elif simulation and action == "inject":
        dev, preset = event.get("device"), event.get("preset")
        if (type(dev) is not int or not 0 <= dev < len(SIM_DEVICES)
                or type(preset) is not int or not 0 <= preset < len(FAULT_PRESETS)):
            return
        state.network_page = "home"
        try:
            msg = inject_and_run_closed_loop(SIM_DEVICES[dev], list(FAULT_PRESETS)[preset],
                                             event.get("pause") is True)
            state.last_action = msg
            st.toast(msg)
        except httpx.HTTPError:
            st.error("Simulator did not confirm the request. Check its state before retrying.")
    elif type(iid) is int and 0 < iid < 2**63:
        state.network_selected = iid
        state.pop("network_device", None)
        if action in ("approve", "reject"):
            process_operator_decision(iid, "APPROVED" if action == "approve" else "REJECTED", True)
        elif action == "resolve_escalation" and simulation and authorized:
            try:
                msg = resolve_simulated_escalation(iid)
                state.last_action = msg
                st.toast(msg)
            except httpx.HTTPError:
                st.error("Simulator did not confirm fault repair.")
        elif action == "verify" and isinstance(rt, LiveRuntime):
            with rt.lock:
                ticket = db.incident(iid)
                if ticket and ticket["status"] == Status.VERIFYING.value:
                    rt.clock.advance(rt.settings.verify_wait_s + 1)
                    rt.engine.step()


# ─── SIDEBAR: LIVE FAULT INJECTOR & CONTROLS ──────────────────────────────────
with st.sidebar:
    st.markdown("## Intelli-Net")
    st.caption(f"{rt.settings.target_mode.upper()}  /  {rt.settings.dashboard_runtime}  /  {rt.settings.mode}")
    st.caption(f"Diagnosis · {rt.settings.llm_provider}")
    authorized = simulation and not rt.settings.dashboard_approval_token
    if rt.settings.dashboard_approval_token:
        entered = st.text_input("Operator credential", type="password")
        authorized = secrets.compare_digest(entered.encode(), rt.settings.dashboard_approval_token.encode())
    if not authorized:
        st.info("Read-only approvals. Use an authorized Discord account or operator credential.")
    st.divider()
    pause_verify = False
    if simulation:
        st.markdown("### Inject a simulated fault")
        target_dev = st.selectbox("Target Switch", SIM_DEVICES)
        preset_key = st.selectbox("Fault Scenario", list(FAULT_PRESETS.keys()))
        if isinstance(rt, LiveRuntime):
            pause_verify = st.checkbox("Pause at VERIFYING step (manual step)", value=False)
        if st.button("🚨 Inject Fault & Run Loop", width="stretch", type="primary"):
            st.session_state.network_page = "home"
            try:
                st.session_state["last_action"] = inject_and_run_closed_loop(target_dev, preset_key, pause_verify)
            except httpx.HTTPError:
                st.session_state["last_action"] = "Simulator did not confirm the request. Check its state before retrying."
            st.rerun()
        if st.session_state.get("last_action"):
            st.caption(st.session_state["last_action"])
    if isinstance(rt, LiveRuntime):
        if st.button("Advance one verification window", width="stretch"):
            with rt.lock:
                rt.clock.advance(rt.settings.verify_wait_s + 1)
                rt.engine.step()
            st.rerun()
        if rt.settings.mode == "closed_loop" and st.button("4-Fault Demo", width="stretch", disabled=not authorized):
            if db.incidents_with_status(*ACTIVE_STATUSES):
                st.warning("Finish pending incidents before starting the showcase.")
            else:
                with rt.lock:
                    rt.net.reset()
                    rt.engine.collector._prev.clear()
                    rt.engine.detector._streaks.clear()
                    run_showcase(rt.engine, rt.net, rt.clock)
                st.session_state.network_page = "home"
                st.session_state.pop("network_selected", None)
                st.session_state.pop("network_device", None)
                st.rerun()
    else:
        st.button("Refresh service data", width="stretch")
        st.caption("The service engine polls independently. Refresh to see the latest stored events.")
    st.divider()
    st.markdown("### Simulated evaluation")
    if st.button("📈 Run 12-Scenario Benchmark", width="stretch"):
        with st.spinner("Running Baseline vs Closed-Loop evaluation..."):
            run_benchmark(db=db)
        st.session_state.network_page = "benchmark"
        st.rerun()

    if isinstance(rt, LiveRuntime):
        with st.expander("Reset embedded simulation"):
            confirm_reset = st.checkbox("Clear this simulation’s tickets and audit history")
            if st.button("Reset network and clear tickets", disabled=not confirm_reset):
                with rt.lock:
                    reset_everything()
                st.session_state.pop("last_action", None)
                st.session_state.network_page = "home"
                st.session_state.pop("network_selected", None)
                st.session_state.pop("network_device", None)
                st.rerun()


# ─── LOAD LIVE SNAPSHOTS & METRICS ────────────────────────────────────────────
handle_network_event(st.session_state.pop("network_request", None))
incidents = db.all_incidents()
latest_samples = db.latest_samples()
active_inc = [i for i in incidents if i["status"] in ACTIVE_STATUSES]
closed_cl = [
    i for i in incidents
    if i["mode"] == "closed_loop" and i["status"] in (Status.RESOLVED.value, Status.ESCALATED.value)
]
resolved_cl = [i for i in closed_cl if i["status"] == Status.RESOLVED.value]

det_times = [float(i["detection_time_s"]) for i in incidents if i.get("detection_time_s") is not None]
mttrs = [float(i["mttr_s"]) for i in resolved_cl if i.get("mttr_s") is not None]
avg_health = (
    round(sum(int(s["overall_health"] or 0) for s in latest_samples) / len(latest_samples))
    if latest_samples else 100
)

if isinstance(rt, LiveRuntime):
    checks = {"Simulator": bool(rt.net.devices), "Engine": bool(latest_samples), "SQLite": bool(db.one("SELECT 1"))}
else:
    checks = service_health(rt.settings, "engine")
    if simulation:
        checks.update(service_health(rt.settings, "simulator"))
checks["Dashboard"] = True

page, selected_id = dashboard_component.render(
    rt, incidents, latest_samples, checks, FAULT_PRESETS, authorized
)


def render_operations():
    # ─── HEADER & KPI STRIP ───────────────────────────────────────────────────────
    mode = "Closed loop" if rt.settings.mode == "closed_loop" else "Monitoring only"
    target = {"sim": "Simulated DNA Center", "lab": "SSH lab", "dnac": "DNA Center reads"}[rt.settings.target_mode]
    st.caption(f"Intelli-Net   /   {target}   /   {mode}   /   {rt.settings.dashboard_runtime.capitalize()}")
    if simulation:
        st.warning("Simulation only. These results do not demonstrate physical network or live DNA Center performance.")
    strip = "".join(
        f'<span><strong class="{"" if ok else "bad"}">●</strong> {label.title()} · {"Ready" if ok else "Unavailable"}</span>'
        for label, ok in checks.items()
    )
    st.markdown(f'<div class="service-strip">{strip}</div>', unsafe_allow_html=True)
    stats = metrics(db)
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Active Incidents", len(active_inc))
    k2.metric("Avg Fleet Health", f"{avg_health} / 100" if latest_samples else "—")
    k3.metric("Avg Detection Time", f"{sum(det_times) / len(det_times):.1f} s" if det_times else "—")
    k4.metric(
        "Verified resolution",
        f"{100.0 * len(resolved_cl) / len(closed_cl):.1f}%" if closed_cl else "—",
    )
    k5.metric("Mean Time To Resolve", f"{sum(mttrs) / len(mttrs):.1f} s" if mttrs else "—")

    # ─── ONE-TAP APPROVAL & VERIFYING BANNERS ─────────────────────────────────────
    if active_inc:
        st.subheader("Active incidents")
        st.dataframe([{"Ticket": i["id"], "Device": i["device"], "Issue": i["issue_type"],
                       "Risk": i["risk"] or "Pending", "Status": i["status"]} for i in active_inc],
                     hide_index=True, width="stretch")
    with st.expander("Closed-loop metrics and definitions"):
        st.dataframe([stats], hide_index=True, width="stretch")
        st.caption("Unattended resolution excludes approvals. Resolution and escalation use closed tickets. "
                   "Approval uses all requests. Rollback uses completed verification attempts. "
                   "Latencies use seconds. Unknown values stay blank.")
    pending_inc = [i for i in incidents if i["status"] == Status.AWAITING_APPROVAL.value
                   and db.pending_approval(i["id"])]
    for p in pending_inc:
        reasons = safe_json(p.get("risk_reasons")) or []
        with st.container(border=True):
            c_info, c_yes, c_no = st.columns([5, 1.3, 1.3])
            with c_info:
                st.markdown(
                    f"### ⚠️ One-Tap Operator Approval Required — Incident #{p['id']}\n"
                    f"**Device:** `{p['device']}` (`{p['interface'] or 'control-plane'}`)  •  "
                    f"**Issue:** `{p['issue_type']}`  •  "
                    f"**Cause:** `{p['root_cause_category']}`  •  "
                    f"**Playbook:** `{p['playbook_id']}`\n\n"
                    f"{redact(p.get('root_cause') or '')}\n\n"
                    f"**Why High Risk:** {' | '.join(reasons)}"
                )
            with c_yes:
                st.write("")
                if st.button("✅ Approve Fix", key=f"app_{p['id']}", disabled=not authorized, width="stretch", type="primary"):
                    process_operator_decision(int(p["id"]), "APPROVED", pause_verify)
                    st.rerun()
            with c_no:
                st.write("")
                if st.button("🛑 Reject & Escalate", key=f"rej_{p['id']}", disabled=not authorized, width="stretch"):
                    process_operator_decision(int(p["id"]), "REJECTED", pause_verify)
                    st.rerun()

    verifying_inc = [i for i in incidents if i["status"] == Status.VERIFYING.value]
    if verifying_inc and isinstance(rt, LiveRuntime):
        with st.container(border=True):
            c_v1, c_v2 = st.columns([5, 1.8])
            with c_v1:
                ids_str = ", ".join(f"#{i['id']} ({i['device']})" for i in verifying_inc)
                st.info(
                    f"🔍 **Awaiting Fresh-Telemetry Verification** on {ids_str}. "
                    f"Click **Verify Fresh Telemetry Now** to advance past the stabilization window."
                )
            with c_v2:
                if st.button("🔍 Verify Fresh Telemetry Now", width="stretch", type="primary"):
                    with rt.lock:
                        rt.clock.advance(rt.settings.verify_wait_s + 1.0)
                        rt.engine.step()
                    st.rerun()


# ─── TAB 1: TELEMETRY & NODE MATRIX ───────────────────────────────────────────
def render_telemetry():
    if not latest_samples:
        st.info("Waiting for engine telemetry. Refresh after the next poll.")
    else:
        st.subheader("Campus Switch Health Matrix")
        active_by_dev: dict[str, list[dict]] = {}
        for inc in active_inc:
            active_by_dev.setdefault(inc["device"], []).append(inc)

        cols = st.columns(min(5, len(latest_samples)))
        for idx, row in enumerate(latest_samples):
            dev = row["device"]
            dev_active = active_by_dev.get(dev, [])
            health = int(row["overall_health"] or 0)
            cpu = float(row["cpu_pct"] or 0.0)
            mem = float(row["memory_pct"] or 0.0)
            ifaces = safe_json(row["interfaces"]) or {}
            up_ports = sum(1 for ic in ifaces.values() if ic.get("oper_status") == "up")

            if dev_active or health <= 40 or cpu >= 80:
                card_cls, badge_cls = "node-crit", "b-crit"
                badge_txt = f"ACTIVE #{dev_active[0]['id']}" if dev_active else "DEGRADED"
            elif health < 90:
                card_cls, badge_cls, badge_txt = "node-warn", "b-warn", "WARNING"
            else:
                card_cls, badge_cls, badge_txt = "node-ok", "b-ok", "HEALTHY"

            role = ("DISTRIBUTION" if dev == "dist1" else "ACCESS") if simulation else "MANAGED"
            with cols[idx % len(cols)]:
                st.markdown(
                    f"""
                    <div class="node-card {card_cls}">
                      <div style="display:flex;justify-content:space-between;align-items:center;">
                        <span class="node-title">{escape(dev)}</span>
                        <span class="badge {badge_cls}">{badge_txt}</span>
                      </div>
                      <p class="node-sub">{role} • {escape(str(row['ip']))}</p>
                      <p class="node-stat"><b>Health:</b> {health} / 100</p>
                      <p class="node-stat"><b>CPU:</b> {cpu:.1f}% &nbsp;|&nbsp; <b>Mem:</b> {mem:.0f}%</p>
                      <p class="node-stat"><b>Links Up:</b> {up_ports} / {len(ifaces)}</p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                st.progress(min(max(health, 0), 100) / 100.0)

        history = db.query(
            "SELECT id, ts, device, cpu_pct FROM telemetry_samples ORDER BY id DESC LIMIT 150"
        )
        if history:
            st.subheader("CPU Utilization Feed (%)")
            hdf = pd.DataFrame(list(reversed(history)))
            # Assign sequential poll index per device so virtual-clock & live polls both chart cleanly
            hdf["Poll #"] = hdf.groupby("device").cumcount() + 1
            pivot = hdf.pivot_table(index="Poll #", columns="device", values="cpu_pct", aggfunc="last")
            st.line_chart(pivot, height=230)

        c_hdr, c_flt = st.columns([3, 1.5])
        with c_hdr:
            st.subheader("Interface Status, Rates & Counter Deltas")
        with c_flt:
            active_only = st.checkbox("Hide unused unprovisioned ports", value=True)

        if_rows = []
        for row in latest_samples:
            ifaces = safe_json(row["interfaces"]) or {}
            for iname, ic in ifaces.items():
                is_unused = (not ic.get("description")) and ic.get("admin_status") == "DOWN"
                if active_only and is_unused:
                    continue
                d = ic.get("delta", {})
                oper = ic.get("oper_status", "down")
                reason = ic.get("status_reason", "")
                state_badge = (
                    "🟢 up" if oper == "up"
                    else ("🟠 admin-down" if ic.get("admin_status") == "DOWN" else f"🔴 {reason}")
                )
                if_rows.append({
                    "Device": str(row["device"]),
                    "Interface": str(iname),
                    "Role / Description": str(ic.get("description") or "—"),
                    "Link State": state_badge,
                    "Speed (Mb/s)": int(ic.get("speed_mbps") or 0),
                    "Duplex": str(ic.get("duplex") or "auto"),
                    "Util %": float(ic.get("util_pct") or 0.0),
                    "Loss % (Δ)": float(d.get("loss_pct") or 0.0),
                    "Drop % (Δ)": float(d.get("drop_pct") or 0.0),
                    "Errors (Δ)": int(d.get("in_errors", 0) + d.get("out_errors", 0)),
                    "Out Drops (Δ)": int(d.get("out_drops") or 0),
                })
        st.dataframe(pd.DataFrame(if_rows), width="stretch", hide_index=True)

# ─── TAB 2: INCIDENTS, PIPELINE STEPPER & EVIDENCE ───────────────────────────
def render_evidence():
    if not incidents:
        st.info("No incidents have been recorded.")
    else:
        idf = pd.DataFrame([
            {
                "Ticket": f"#{i['id']}",
                "Device": str(i["device"]),
                "Target": str(i["interface"] or "control-plane"),
                "Issue Type": str(i["issue_type"]),
                "Diagnosed Cause": str(i["root_cause_category"] or "—"),
                "Playbook": str(i["playbook_id"] or "—"),
                "Risk": str(i["risk"] or "—"),
                "Status": str(i["status"]),
                "Outcome": str(i["resolution"] or "IN_PROGRESS"),
                "Detect (s)": (
                    f"{float(i['detection_time_s']):.1f}"
                    if i.get("detection_time_s") is not None else "—"
                ),
                "MTTR (s)": f"{float(i['mttr_s']):.1f}" if i.get("mttr_s") is not None else "—",
                "Detected At": fmt_ts(i["detected_at"]),
            }
            for i in incidents
        ])
        with st.expander("Incident history"):
            st.dataframe(idf, width="stretch", hide_index=True)

        options = {
            f"Incident #{i['id']} — {i['device']} | {i['issue_type']} ({i['status']})": int(i["id"])
            for i in incidents
        }
        if page == "evidence":
            inc = db.incident(selected_id)
        else:
            index = next((i for i, iid in enumerate(options.values()) if iid == selected_id), 0)
            chosen_label = st.selectbox("Inspect incident", list(options), index=index,
                                        key=f"inspect_{selected_id}")
            inc = db.incident(options[chosen_label])

        if inc:
            st.markdown(render_pipeline_stepper(inc), unsafe_allow_html=True)

            conf_str = f"{100 * float(inc['confidence']):.0f}%" if inc.get("confidence") is not None else "—"
            mttr_str = f"{float(inc['mttr_s']):.1f} s" if inc.get("mttr_s") is not None else "—"
            st.subheader(f"Incident #{inc['id']} · {inc['issue_type']}")
            st.text(f"{inc['device']}  /  {inc['interface'] or 'device-wide'}  /  {inc['status']}")
            st.text(redact(inc.get("root_cause") or "Diagnosis pending"))
            st.caption(f"{inc['diagnosis_source'] or 'Pending'} · Confidence {conf_str} · MTTR {mttr_str}")
            pb = PLAYBOOKS.get(inc["playbook_id"])
            if pb:
                st.markdown(f"**{pb.id}** · {pb.description}")
                st.text(f"Selected for {inc['root_cause_category']} · " +
                        " / ".join(safe_json(inc["risk_reasons"]) or [inc["risk"] or "No change assessed"]))
            decision_row = db.latest_approval(inc["id"])
            if decision_row:
                st.text(f"Approval {decision_row['decision']} · {decision_row['decided_by'] or 'Awaiting operator'}"
                        f" · {decision_row['channel'] or 'pending'} · {fmt_ts(decision_row['decided_at'])}")
            elif inc["risk"] == "LOW":
                st.caption("Approval was not required by the risk gate.")
            if inc["escalation_reason"]:
                st.error(redact(inc["escalation_reason"]))
            trace = db.query("SELECT ts,stage,actor,action,ok FROM audit_log WHERE incident_id=? "
                             "AND (actor!='MCP_READ' OR ok=0) ORDER BY id", (inc["id"],))
            st.markdown("#### Incident timeline")
            st.dataframe([{"Time": fmt_ts(a["ts"]), "Stage": a["stage"], "Actor": a["actor"],
                           "Event": a["action"].replace("_", " "), "Result": "OK" if a["ok"] else "Review"}
                          for a in trace], width="stretch", hide_index=True)
            with st.expander("Detection trigger and cited evidence", expanded=True):
                st.json(safe_json(inc["trigger"]) or {})
                for item in (safe_json(inc.get("diagnosis")) or {}).get("evidence_cited", []):
                    st.text(redact(item))

            c_ev, c_bk = st.columns(2)
            with c_ev:
                st.markdown("#### 🔎 Collected Diagnostic Evidence (via MCP Read Tools)")
                ev_rows = db.evidence_for(inc["id"])
                if not ev_rows:
                    st.caption("No evidence recorded.")
                for ev in ev_rows:
                    with st.expander(f"[{ev['kind'].upper()}] {ev['name']}"):
                        parsed_ev = safe_json(redact(ev["payload"] or ""))
                        if isinstance(parsed_ev, (dict, list)):
                            st.json(parsed_ev)
                        else:
                            st.code(str(parsed_ev), language="text")

            with c_bk:
                st.markdown("#### 🛡️ Safety Guardrails (Config Backup, Verify & Rollback)")
                if inc.get("backup_id"):
                    bk = db.get_backup(int(inc["backup_id"]))
                    if not bk:
                        st.error("Missing backup record. Review required.")
                        st.stop()
                    st.success(
                        f"**Pre-Change Backup `#{bk['id']}` Saved**  \n"
                        f"Device Flash: `{bk['device_file']}`  \n"
                        f"SHA-256: `{bk['sha256'][:24]}...`"
                    )
                    st.code(bk["sha256"], language="text")
                else:
                    st.info("No device configuration write was performed for this incident.")

                vr = safe_json(inc.get("verify_result"))
                if isinstance(vr, dict) and "passed" in vr:
                    if vr["passed"]:
                        st.success(f"**Fresh-Telemetry Verification PASSED:** {vr.get('reason')}")
                    else:
                        st.error(f"**Fresh-Telemetry Verification FAILED:** {vr.get('reason')}")
                    if "rollback" in vr:
                        if vr["rollback"].get("hash_verified") is True:
                            st.success("Rollback verified · restored configuration matches the pre-change SHA-256.")
                        else:
                            st.error("Rollback unconfirmed · manual recovery required.")
                    st.json({k: vr[k] for k in ("metrics", "checked_at") if k in vr})
                elif inc["status"] == Status.VERIFYING.value:
                    st.warning("Stabilization window active — awaiting fresh post-fix telemetry poll.")

# ─── TAB 3: COMPARATIVE EVALUATION ────────────────────────────────────────────
def render_benchmark():
    st.info("Simulated trials with virtual time. Manual closure is assumed at 480 s and high-risk approval at 15 s. "
            "MTTR covers resolved incidents only. Physical hardware and model accuracy are outside this comparison.")
    eval_rows = db.query("SELECT * FROM eval_results ORDER BY id DESC")
    if not eval_rows:
        st.info("Click **Run 12-Scenario Benchmark** in the sidebar to evaluate Intelli-Net vs Baseline.")
    else:
        edf = pd.DataFrame(eval_rows)
        latest_run = str(edf["run_id"].iloc[0])
        run_df = edf[edf["run_id"] == latest_run].copy()
        st.subheader(f"Comparative evaluation · {latest_run} · {run_df['scenario'].nunique()} scenarios")

        summary_rows = []
        for mode_key, label in (("baseline", "Monitoring-Only Baseline (Minor Project)"),
                                ("closed_loop", "Intelli-Net (Safety-Guarded Closed-Loop)")):
            sub = run_df[run_df["mode"] == mode_key]
            if sub.empty:
                continue
            det_s = sub["detection_time_s"].dropna()
            diag_s = sub["diagnosis_correct"].dropna()
            mttr_s = sub["mttr_s"].dropna()
            summary_rows.append({
                "System Mode": label,
                "Mode Key": mode_key,
                "Trials": int(len(sub)),
                "Detection Rate (%)": round(100.0 * float(sub["detected"].mean()), 1),
                "Avg Detection Time (s)": round(float(det_s.mean()), 2) if not det_s.empty else None,
                "Diagnosis Accuracy (%)": round(100.0 * float(diag_s.mean()), 1) if not diag_s.empty else None,
                "Unattended": int((sub["outcome"] == "AUTO_RESOLVED").sum()),
                "Approved": int((sub["outcome"] == "APPROVED_RESOLVED").sum()),
                "Closed-Loop Resolution (%)": round(100.0 * float(sub["auto_resolved"].mean()), 1),
                "Avg MTTR (s)": round(float(mttr_s.mean()), 2) if not mttr_s.empty else None,
                "Auto-Rollbacks Verified": int(sub["rolled_back"].sum()),
            })
        sum_df = pd.DataFrame(summary_rows)
        st.dataframe(sum_df.drop(columns=["Mode Key"]), width="stretch", hide_index=True)

        if len(sum_df) == 2:
            b_row = sum_df[sum_df["Mode Key"] == "baseline"].iloc[0]
            c_row = sum_df[sum_df["Mode Key"] == "closed_loop"].iloc[0]
            m1, m2, m3 = st.columns(3)
            m1.metric(
                "Closed-loop detection",
                f"{c_row['Detection Rate (%)']}%",
                delta=f"{c_row['Detection Rate (%)'] - b_row['Detection Rate (%)']:+.1f} pp vs baseline",
            )
            expected = {sc.name for sc in BENCHMARK_SCENARIOS if sc.expect_rollback}
            rb_cases = run_df[(run_df["mode"] == "closed_loop") & run_df["scenario"].isin(expected)]
            count = len(rb_cases)
            confirmed = int(rb_cases["rolled_back"].sum())
            m2.metric(
                "Closed-Loop MTTR",
                f"{c_row['Avg MTTR (s)']} s" if pd.notna(c_row["Avg MTTR (s)"]) else "—",
                help="Virtual seconds from detection to verified recovery, excluding unresolved trials.",
            )
            m3.metric(
                "Verified rollback trials",
                f"{confirmed} / {count}" if count else "—",
                help="Trials designed to fail remediation with a confirmed rollback hash.",
            )

            ch1, ch2 = st.columns(2)
            chart_idx = sum_df.set_index("Mode Key")
            with ch1:
                st.markdown("**Mean Time To Resolve — MTTR (seconds, lower is better)**")
                if chart_idx["Avg MTTR (s)"].notna().any():
                    st.bar_chart(chart_idx["Avg MTTR (s)"])
                else:
                    st.caption("No resolved trials in this run.")
            with ch2:
                st.markdown("**Detection Rate vs Closed-Loop Resolution (%)**")
                st.bar_chart(chart_idx[["Detection Rate (%)", "Closed-Loop Resolution (%)"]], stack=False)

        st.subheader("Per-Scenario Breakdown")
        scen_df = pd.DataFrame([
            {
                "Mode": str(r["mode"]),
                "Scenario": str(r["scenario"]),
                "Issue Type": str(r["issue_type"]),
                "Ground Truth": str(r["ground_truth"]),
                "Detected": "✅" if r["detected"] else "❌ Missed",
                "Detect (s)": f"{float(r['detection_time_s']):.1f}" if pd.notna(r["detection_time_s"]) else "—",
                "Diagnosed Cause": str(r["diagnosed_cause"] or "—"),
                "Playbook": str(r["playbook_id"] or "—"),
                "Outcome": str(r["outcome"]),
                "MTTR (s)": f"{float(r['mttr_s']):.1f}" if pd.notna(r["mttr_s"]) else "—",
                "Rolled Back": "↩️ Yes" if r["rolled_back"] else "—",
            }
            for _, r in run_df.iterrows()
        ])
        st.dataframe(scen_df, width="stretch", hide_index=True)

# ─── TAB 4: GUARDRAIL AUDIT LOG ───────────────────────────────────────────────
def render_audit():
    audits = db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT 300")
    if not audits:
        st.info("Audit log is empty.")
    else:
        actors = ["ALL"] + sorted({str(a["actor"]) for a in audits})
        sel_actor = st.selectbox("Filter by Pipeline Actor:", actors)
        filtered = [a for a in audits if sel_actor == "ALL" or a["actor"] == sel_actor]

        adf = pd.DataFrame([
            {
                "Log #": int(a["id"]),
                "Time": fmt_ts(a["ts"]),
                "Ticket": f"#{a['incident_id']}" if a["incident_id"] is not None else "—",
                "Stage": str(a["stage"]),
                "Actor": str(a["actor"]),
                "Action": str(a["action"]),
                "Result": "✅ OK" if a["ok"] else "❌ BLOCKED / FAIL",
                "Detail": redact(str(a["detail"] or "")),
            }
            for a in filtered
        ])
        st.dataframe(adf, width="stretch", hide_index=True)

# Native diagnostic views also provide a keyboard-friendly alternative to the map.
pages = {
    "telemetry": render_telemetry,
    "evidence": render_evidence,
    "benchmark": render_benchmark,
    "audit": render_audit,
}
if page in ("evidence", "benchmark", "audit"):
    labels = {"evidence": "Diagnostic evidence and verification details",
              "benchmark": "Detailed benchmark results", "audit": "Full audit log and filters"}
    with st.expander(labels[page], expanded=page == "audit" and not selected_id):
        pages[page]()
elif page in pages:
    pages[page]()
elif page == "home":
    with st.expander("Operations and diagnostics"):
        render_operations()
        tabs = st.tabs(["Telemetry", "Incidents & RCA", "Benchmark", "Audit log"])
        for tab, render in zip(tabs, pages.values()):
            with tab:
                render()
