"""Small, read-only projections of engine records for the operations console."""
from __future__ import annotations

import json
import math

from .config import Thresholds
from .db import Database
from .models import ACTIVE_STATUSES
from .validation import redact

UPLINK = "GigabitEthernet1/0/1"
ACCESS = ("sw1", "sw2", "sw3", "sw4")
SIM_DEVICES = (*ACCESS, "dist1")
ISSUES = {
    "HIGH_CPU": ("High CPU", "cpu", "CPU utilization", "cpu_pct"),
    "PACKET_LOSS": ("Packet loss", "loss", "Packet error ratio", "loss_pct"),
    "INTERFACE_FAILURE": ("Port down", "down", "Port state", "oper_status"),
    "CONGESTION": ("Congestion", "meter", "Output drop rate", "drop_pct"),
}


def _object(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def _port(value):
    return str(value or "").replace("GigabitEthernet", "Gi")


def devices(db: Database, samples: list[dict], simulation: bool, limits: Thresholds) -> list[dict]:
    """Only the simulator has a known fixed wiring plan. Require both ends."""
    rows = {s["device"]: s for s in samples}
    ports = {name: _object(s["interfaces"]) for name, s in rows.items()
             if s["reachability"] == "REACHABLE"}
    result = []
    for name in SIM_DEVICES if simulation else sorted(rows):
        s = rows.get(name, {})
        state = "Unknown"
        peer = None
        if simulation and name in ACCESS:
            peer = f"GigabitEthernet1/0/{name[-1]}"
            ends = (ports.get(name, {}).get(UPLINK, {}), ports.get("dist1", {}).get(peer, {}))
            links = [end.get("oper_status") for end in ends]
            if "down" in links:
                state = "Link down"
            elif links == ["up", "up"]:
                state = "Link up"
                for end, device, port in zip(ends, (name, "dist1"), (UPLINK, peer)):
                    delta = end.get("delta", {})
                    if delta.get("dt") == 0:
                        # The engine and verifier can poll at the same virtual
                        # instant. Only the first poll measured a time interval.
                        first = db.one("SELECT interfaces FROM telemetry_samples WHERE device=? "
                                       "AND ts=? ORDER BY id LIMIT 1", (device, rows[device]["ts"]))
                        if first:
                            delta = _object(first["interfaces"]).get(port, {}).get("delta", delta)
                    if delta.get("out_drops", 0) > 0 and (
                        delta.get("drop_pct", 0) >= limits.congestion_drop_pct
                        or end.get("util_pct", 0) >= limits.congestion_util_pct
                    ):
                        state = "Congested"
        result.append(dict(name=name.upper(), peer=_port(peer), state=state,
                           health=s.get("overall_health"), cpu=s.get("cpu_pct"),
                           memory=s.get("memory_pct"), reach=s.get("reachability", "No sample")))
    return result


def _priority(row):
    order = {"AWAITING_APPROVAL": 0, "VERIFYING": 1, "ESCALATED": 3}
    return (order.get(row["status"], 2 if row["status"] in ACTIVE_STATUSES else 4),
            -row["detected_at"], row["id"])


def tickets(incidents: list[dict], simulation: bool) -> list[dict]:
    result = []
    for row in sorted(incidents, key=_priority):
        name, icon, _, _ = ISSUES.get(row["issue_type"], ("Other", "alert", "", ""))
        if (simulation and icon == "down" and row["device"] in ACCESS
                and row["interface"] == UPLINK):
            name = "Uplink down"
        verdict = _object(row.get("verify_result"))
        result.append(dict(id=row["id"], dev=row["device"].upper(), name=name, kind=icon,
                           port=_port(row["interface"]) or ("CPU" if icon == "cpu" else "—"),
                           risk=(row["risk"] or "Pending").title(), status=row["status"],
                           verified=row["status"] == "RESOLVED" and verdict.get("passed") is True))
    return result


def _number(value, key):
    if key == "oper_status":
        return {"up": 1, "down": 0}.get(value)
    if isinstance(value, (float, int)) and math.isfinite(value):
        return round(value, 3)
    return None


def _series(db, inc, key, before, after):
    """Include a pre-fault sample, bound long service histories and preserve
    same-timestamp polls on either side of a change in virtual time."""
    detected = inc["detected_at"]
    end = inc["verified_at"] or inc["closed_at"] or db.clock.now()
    start = inc["fault_injected_at"] or detected
    args = (inc["device"], start)
    prior = db.query("SELECT ts,cpu_pct,interfaces FROM telemetry_samples "
                     "WHERE device=? AND ts<=? ORDER BY ts DESC,id DESC LIMIT 1", args)
    rows = db.query("SELECT ts,cpu_pct,interfaces FROM telemetry_samples "
                    "WHERE device=? AND ts>? AND ts<=? ORDER BY ts,id LIMIT 96", (*args, end))
    points = []
    for sample in prior + rows:
        if key == "cpu_pct":
            value = sample["cpu_pct"]
        else:
            iface = _object(sample["interfaces"]).get(inc["interface"], {})
            source = iface if key == "oper_status" else iface.get("delta", {})
            if source.get("dt") == 0 and sample["ts"] >= detected:
                continue
            value = source.get(key)
        value = _number(value, key)
        if value is not None:
            points.append((sample["ts"], value))
    if before is not None and (detected, before) not in points:
        points.insert(0, (detected, before))
    if inc["verified_at"] and after is not None:
        # Counter deltas in the verifier use its own post-change baseline.
        points = [p for p in points if p[0] < end] + [(end, after)]
    points.sort(key=lambda p: p[0])
    base = points[0][0] if points else detected
    series = []
    for ts, value in dict.fromkeys(points):
        if ts < detected or (ts == detected and value == before):
            stage = 0
        elif inc["remediated_at"] and ts <= inc["remediated_at"]:
            stage = 3
        else:
            stage = 4
        series.append([round(ts - base, 2), value, stage])
    return series


def detail(db: Database, inc: dict, limits: Thresholds, replay: bool = False) -> dict:
    _, _, measure, key = ISSUES.get(inc["issue_type"], ("", "", "Reading", ""))
    trigger = _object(inc["trigger"])
    verdict = _object(inc["verify_result"])
    before = _number(trigger.get(key), key)
    after = _number(_object(verdict.get("metrics")).get(key), key)
    threshold = {"cpu_pct": limits.cpu_high_pct, "loss_pct": limits.loss_pct,
                 "drop_pct": limits.congestion_drop_pct}.get(key)
    approval = db.latest_approval(inc["id"]) or {}
    backup = db.one("SELECT sha256 FROM config_backups WHERE id=? AND incident_id=?",
                    (inc["backup_id"], inc["id"])) or {}
    reasons = json.loads(inc["risk_reasons"] or "[]") or []
    rollback = None
    if "rollback" in verdict:
        rollback = _object(verdict["rollback"]).get("hash_verified") is True
    outcome = _port(redact(verdict.get("reason") or inc["escalation_reason"] or ""))
    if rollback is not None and key == "drop_pct" and after is not None:
        recovery = ("The previous configuration was restored." if rollback
                    else "Configuration restoration is unconfirmed.")
        outcome = f"Output drops were still at {after:g}% during verification. {recovery} Operator review required."
    return dict(
        measure=measure, binary=key == "oper_status", before=before, after=after,
        admin=trigger.get("admin_status"), limit=threshold,
        cause=_port(redact(inc["root_cause"] or "Diagnosis pending")),
        category=(inc["root_cause_category"] or "Diagnosis pending").replace("_", " ").capitalize(),
        plan=inc["playbook_id"], riskReason=redact(" · ".join(reasons)),
        approval=approval.get("decision"), actor=redact(approval.get("decided_by") or ""),
        backup=backup.get("sha256"), rollback=rollback, passed=verdict.get("passed"),
        outcome=outcome,
        duration=inc["mttr_s"], applied=inc["remediated_at"] is not None,
        series=_series(db, inc, key, before, after) if replay else [],
    )
