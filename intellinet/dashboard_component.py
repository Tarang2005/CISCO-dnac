"""Streamlit bridge for the Network map and Recovery replay."""
from pathlib import Path

import streamlit as st

from . import dashboard_data as views
from .dashboard_runtime import LiveRuntime


_assets = Path(__file__).with_name("ui")


def _register():
    return st.components.v2.component(
        "intellinet_network",
        html='<div class="in-app"></div>',
        css=(_assets / "network.css").read_text(encoding="utf-8"),
        js=(_assets / "network.js").read_text(encoding="utf-8"),
    )


def _request():
    # Triggers are one-shot events. Never replay an action on a later refresh.
    st.session_state.network_request = st.session_state.network_panel.event


def _comparison(db):
    return db.query("""
        SELECT mode, COUNT(*) AS trials, SUM(detected) AS detected,
               ROUND(AVG(detection_time_s), 2) AS detection,
               ROUND(AVG(mttr_s), 2) AS resolution,
               SUM(outcome='AUTO_RESOLVED') AS unattended,
               SUM(outcome='APPROVED_RESOLVED') AS approved,
               SUM(rolled_back) AS restored
          FROM eval_results
         WHERE run_id=(SELECT run_id FROM eval_results ORDER BY id DESC LIMIT 1)
         GROUP BY mode ORDER BY mode
    """)


def _timeline(db, inc):
    if not inc:
        return []
    return db.query("""
        SELECT ROUND(ts-?, 1) AS elapsed, stage, actor, action, ok
          FROM audit_log WHERE incident_id=? AND (actor!='MCP_READ' OR ok=0)
         ORDER BY id
    """, (inc["detected_at"], inc["id"]))


def render(rt, rows, samples, checks, presets, authorized):
    settings = rt.settings
    sim = settings.target_mode == "sim"
    page = st.session_state.get("network_page", "home")
    tickets = views.tickets(rows, sim)
    devices = views.devices(rt.db, samples, sim, settings.thresholds)
    selected = st.session_state.get("network_selected")
    device = st.session_state.get("network_device")
    if device:
        selected = next((t["id"] for t in tickets if t["dev"] == device), None)
    if tickets and (not device or page in ("evidence", "replay")):
        if not any(t["id"] == selected for t in tickets):
            selected = tickets[0]["id"]
    inc = next((r for r in rows if r["id"] == selected), None)
    if inc:
        device = inc["device"].upper()
    if not inc and page == "evidence":
        page = "home"
    detail = views.detail(rt.db, inc, settings.thresholds, page == "replay") if inc else None
    seq = int(st.session_state.get("_network_seq", 0)) + 1
    st.session_state["_network_seq"] = seq
    data = dict(
        seq=seq,
        page=page, tickets=tickets, selected=selected, detail=detail, devices=devices,
        comparison=_comparison(rt.db) if page == "benchmark" else [],
        timeline=_timeline(rt.db, inc) if page == "audit" else [],
        device=next((i for i, d in enumerate(devices) if d["name"] == device), 0),
        presets=list(presets) if sim else [], ready=all(checks.values()),
        sim=sim, target={"sim": "Simulation", "dnac": "DNA Center", "lab": "SSH lab"}[settings.target_mode],
        embedded=isinstance(rt, LiveRuntime), canApprove=authorized and settings.mode == "closed_loop",
        mode="Closed loop" if settings.mode == "closed_loop" else "Monitoring only",
        diagnosis="Rule-based diagnosis" if settings.llm_provider == "rules" else settings.llm_provider,
    )
    network = _register()
    network(key="network_panel", data=data, on_event_change=_request)
    return page, selected
