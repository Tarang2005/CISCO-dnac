"""Safety Core (Slide 8 Guardrails):
  - Risk-Tier Gate (low-risk auto vs high-risk operator approval)
  - Config Backup (via MCP write tool)
  - Playbook Executor (via MCP write tool)
  - Verifier (fresh telemetry + counter deltas after stabilization window)
  - Auto Rollback (`configure replace` + SHA-256 check when verification fails)
  - Escalate to Human (full evidence + diagnosis + rollback status)
"""
from __future__ import annotations

import json
from typing import Any

from .collector import DeviceSnapshot, TelemetryCollector
from .config import Settings, Thresholds
from .db import Database
from .evidence import EvidenceBundle
from .mcp_server import NetworkTools
from .models import IssueType, Risk, Status
from .playbooks import CAUSE_TO_PLAYBOOK, PLAYBOOKS

_LINK_DISRUPTIVE_PLAYBOOKS = {
    "PB_INTF_NO_SHUT",
    "PB_INTF_ERRDISABLE_RECOVER",
    "PB_INTF_AUTONEG",
    "PB_RESTORE_SPEED_AUTO",
}


def assess_risk(playbook_id: str, device_role: str = "ACCESS", is_uplink: bool = False) -> tuple[Risk, list[str]]:
    pb = PLAYBOOKS[playbook_id]
    if pb.mode == "none":
        return Risk.LOW, ["Escalation-only playbook (no device modification)"]

    reasons: list[str] = []
    risk = pb.base_risk
    if pb.base_risk == Risk.HIGH:
        reasons.append(f"Playbook {pb.id} is classified HIGH risk")
    if device_role.upper() != "ACCESS":
        risk = Risk.HIGH
        reasons.append(f"Device role is {device_role.upper()} (multi-switch blast radius)")
    if is_uplink and pb.id in _LINK_DISRUPTIVE_PLAYBOOKS:
        risk = Risk.HIGH
        reasons.append("Target port is an inter-switch trunk/uplink")
    if not reasons:
        reasons.append("Low-risk scoped change on an access switch")
    return risk, reasons


def check_verification(incident: dict, snap: DeviceSnapshot, thresholds: Thresholds) -> dict:
    """Evaluate fresh telemetry after remediation. Never claims pass without fresh metrics."""
    issue = incident["issue_type"]
    iface = incident.get("interface")

    if issue == IssueType.HIGH_CPU.value:
        passed = snap.cpu_pct <= thresholds.cpu_ok_pct
        return {
            "passed": passed,
            "checked_at": snap.ts,
            "metrics": {"cpu_pct": snap.cpu_pct, "cpu_ok_pct": thresholds.cpu_ok_pct},
            "reason": (
                f"CPU dropped to {snap.cpu_pct}% (<= {thresholds.cpu_ok_pct}%)"
                if passed
                else f"CPU remains elevated at {snap.cpu_pct}% (> {thresholds.cpu_ok_pct}%)"
            ),
        }

    ic = snap.interfaces.get(iface or "")
    if ic is None:
        return {
            "passed": False,
            "checked_at": snap.ts,
            "metrics": {},
            "reason": f"Interface '{iface}' missing from fresh telemetry snapshot",
        }
    delta = ic["delta"]

    if issue == IssueType.INTERFACE_FAILURE.value:
        passed = (
            ic["oper_status"] == "up"
            and ic["admin_status"] == "UP"
            and ic["status_reason"] == "connected"
        )
        return {
            "passed": passed,
            "checked_at": snap.ts,
            "metrics": {
                "admin_status": ic["admin_status"],
                "oper_status": ic["oper_status"],
                "status_reason": ic["status_reason"],
            },
            "reason": (
                f"{iface} is up/up (connected)"
                if passed
                else f"{iface} is still {ic['oper_status']} ({ic['status_reason']})"
            ),
        }

    if issue == IssueType.PACKET_LOSS.value:
        new_errs = delta["in_errors"] + delta["out_errors"]
        passed = (
            ic["oper_status"] == "up"
            and delta["loss_pct"] < thresholds.loss_pct
            and new_errs == 0
        )
        return {
            "passed": passed,
            "checked_at": snap.ts,
            "metrics": {
                "oper_status": ic["oper_status"],
                "duplex": ic["duplex"],
                "loss_pct": delta["loss_pct"],
                "new_errors": new_errs,
            },
            "reason": (
                f"{iface} running {ic['duplex']}-duplex with 0 new errors (loss={delta['loss_pct']}%)"
                if passed
                else f"{iface} still seeing packet errors (new_errors={new_errs}, loss={delta['loss_pct']}%)"
            ),
        }

    if issue == IssueType.CONGESTION.value:
        passed = (
            ic["oper_status"] == "up"
            and delta["drop_pct"] < thresholds.congestion_drop_pct
            and delta["out_drops"] == 0
        )
        return {
            "passed": passed,
            "checked_at": snap.ts,
            "metrics": {
                "oper_status": ic["oper_status"],
                "speed_mbps": ic["speed_mbps"],
                "util_pct": ic["util_pct"],
                "drop_pct": delta["drop_pct"],
                "new_out_drops": delta["out_drops"],
            },
            "reason": (
                f"{iface} seeing 0 new output drops (util={ic['util_pct']}%, speed={ic['speed_mbps']}Mb/s)"
                if passed
                else f"{iface} still dropping packets (new_out_drops={delta['out_drops']}, drop_pct={delta['drop_pct']}%)"
            ),
        }

    return {"passed": False, "checked_at": snap.ts, "metrics": {}, "reason": f"Unknown issue_type {issue}"}


class SafetyCoordinator:
    """Drives Risk-Tier Gate -> Backup -> Playbook -> Verify -> Rollback / Escalate."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        tools: NetworkTools,
        collector: TelemetryCollector,
    ):
        self.settings = settings
        self.db = db
        self.tools = tools
        self.collector = collector

    def gate_and_act(self, incident: dict, bundle: EvidenceBundle | None = None) -> dict:
        iid = int(incident["id"])
        inc = self.db.incident(iid) or incident
        pb_id = inc["playbook_id"]
        if self.settings.mode != "closed_loop" or inc["mode"] != "closed_loop" or inc["status"] != "DIAGNOSED":
            raise ValueError("Expected a diagnosed closed-loop incident")
        if pb_id not in PLAYBOOKS:
            return self.escalate(iid, "Unknown playbook")
        role = bundle.device_role if bundle else "UNKNOWN"
        is_uplink = (bundle.neighbor is not None) if bundle else False

        if pb_id == "PB_ESCALATE_ONLY":
            return self.escalate(
                iid,
                reason=f"Unfixable or manual-only root cause ({inc.get('root_cause_category')}); handing off to engineer.",
            )

        risk, reasons = assess_risk(pb_id, device_role=role, is_uplink=is_uplink)
        self.db.update_incident(iid, risk=risk.value, risk_reasons=reasons)
        self.db.audit(
            "risk_gate", "ENGINE", "risk_assessed", incident_id=iid,
            detail={"playbook_id": pb_id, "risk": risk.value, "reasons": reasons},
        )

        if risk == Risk.HIGH:
            now = self.db.clock.now()
            self.db.request_approval(iid, self.settings.approval_timeout_s)
            self.db.update_incident(
                iid,
                status=Status.AWAITING_APPROVAL.value,
                approval_requested_at=now,
            )
            inc_now = self.db.incident(iid)
            self.db.enqueue("APPROVAL_REQUEST", iid, {
                "incident_id": iid,
                "device": inc_now["device"],
                "ip": inc_now["ip"],
                "issue_type": inc_now["issue_type"],
                "interface": inc_now["interface"],
                "root_cause_category": inc_now["root_cause_category"],
                "root_cause": inc_now["root_cause"],
                "playbook_id": pb_id,
                "playbook_params": _loads(inc_now["playbook_params"]),
                "risk": risk.value,
                "risk_reasons": reasons,
            })
            self.db.audit("risk_gate", "ENGINE", "awaiting_operator_approval", incident_id=iid)
            return self.db.incident(iid)

        return self.execute_remediation(iid)

    def check_approval(self, incident_id: int) -> dict:
        inc = self.db.incident(incident_id)
        if not inc or inc["status"] != Status.AWAITING_APPROVAL.value:
            return inc
        app = self.db.latest_approval(incident_id)
        now = self.db.clock.now()

        req_at = inc["approval_requested_at"]
        if (not app or app["decision"] == "EXPIRED" or req_at is None
                or now - req_at >= self.settings.approval_timeout_s):
            self.db.decide_approval(incident_id, "EXPIRED", "timeout", "engine")
            return self.escalate(incident_id, "Operator approval timed out or expired.")

        if app["decision"] == "APPROVED":
            if not self.db.authorized(incident_id):
                return self.escalate(incident_id, "Approval no longer valid.")
            return self.execute_remediation(incident_id)

        if app and app["decision"] == "REJECTED":
            return self.escalate(
                incident_id,
                reason=f"Operator {app.get('decided_by') or 'unknown'} rejected playbook {inc['playbook_id']}.",
            )

        return inc

    def can_execute(self, inc: dict) -> bool:
        pb = PLAYBOOKS.get(inc["playbook_id"])
        if (not pb or pb.mode == "none" or self.settings.mode != "closed_loop"
                or inc["mode"] != "closed_loop" or inc["device"] not in self.settings.write_allowlist
                or inc["issue_type"] != pb.issue_type or inc["root_cause_category"] not in CAUSE_TO_PLAYBOOK
                or CAUSE_TO_PLAYBOOK[inc["root_cause_category"]] != pb.id
                or (inc["confidence"] or 0) < self.settings.llm_min_confidence):
            return False
        if inc["risk"] == "HIGH":
            return inc["status"] == "AWAITING_APPROVAL" and self.db.authorized(inc["id"])
        return inc["risk"] == "LOW" and pb.base_risk == Risk.LOW and inc["status"] == "DIAGNOSED"

    def execute_remediation(self, incident_id: int, *, backup_id: int | None = None) -> dict:
        inc = self.db.incident(incident_id)
        if inc["status"] not in {"DIAGNOSED", "AWAITING_APPROVAL"}:
            return inc
        if not self.can_execute(inc):
            return self.escalate(incident_id, "Guardrail refused unauthorized plan or expired approval.")
        if not self.db.claim_change(incident_id, inc["status"]):
            latest = self.db.incident(incident_id)
            if latest["status"] != inc["status"]:
                return latest
            return self.escalate(incident_id, "Another change on this device needs verification first.")
        device = inc["device"]
        pb_id = inc["playbook_id"]
        params = _loads(inc.get("playbook_params")) or {}
        require_approval = inc.get("risk") == Risk.HIGH.value
        if require_approval:
            app = self.db.latest_approval(incident_id)
            self.db.update_incident(incident_id, approved_at=(app or {}).get("decided_at"))
        try:
            if backup_id is None:
                backup = self.tools.backup_running_config(device, incident_id=incident_id)
                backup_id = int(backup["backup_id"])
            self.db.update_incident(incident_id, backup_id=backup_id)
            self.tools.apply_playbook(
                device=device,
                playbook_id=pb_id,
                backup_id=backup_id,
                params=params,
                incident_id=incident_id,
                require_approval=require_approval,
            )
            post_fix_snap = self.collector.poll_device(device, incident_id=incident_id)
        except Exception as exc:
            if self.db.one("SELECT 1 FROM audit_log WHERE incident_id=? AND action='write_started'", (incident_id,)):
                return self.failed_change(incident_id, {"passed": False,
                    "reason": f"Change or post-change poll failed ({type(exc).__name__})"})
            return self.escalate(incident_id, f"Remediation blocked before change ({type(exc).__name__}).")

        baseline_ifaces = {
            k: {c: v[c] for c in ("in_pkts", "out_pkts", "in_errors", "out_errors", "crc", "late_collisions", "out_drops")}
            for k, v in post_fix_snap.interfaces.items()
        }
        now = self.db.clock.now()
        self.db.update_incident(
            incident_id,
            status=Status.VERIFYING.value,
            remediated_at=now,
            verify_due_at=now + self.settings.verify_wait_s,
            verify_result={"baseline_at": now, "baseline_interfaces": baseline_ifaces},
        )
        return self.db.incident(incident_id)

    def verify_if_due(self, incident_id: int) -> dict:
        inc = self.db.incident(incident_id)
        if not inc or inc["status"] != Status.VERIFYING.value:
            return inc
        now = self.db.clock.now()
        due = inc.get("verify_due_at") or now
        if now < due:
            return inc

        try:
            snap = self.collector.poll_device(inc["device"], incident_id=incident_id)
            saved = _loads(inc.get("verify_result")) or {}
            base_ifaces = saved.get("baseline_interfaces") or {}
            base_at = float(saved["baseline_at"])
            if snap.ts <= base_at or snap.ts < due or snap.device != inc["device"] or snap.reachability != "REACHABLE":
                raise ValueError("No fresh sample")
            if inc["issue_type"] in {"PACKET_LOSS", "CONGESTION"}:
                port = inc["interface"]
                cur, prev = snap.interfaces[port], base_ifaces[port]
                if (not {"in_errors", "out_errors", "out_drops"}.issubset(cur.get("observed", []))
                        or any(cur[k] < prev[k] for k in prev) or cur["out_pkts"] <= prev["out_pkts"]):
                    raise ValueError("Incomplete or reset counters")
            snap = _apply_window_baseline(snap, base_at, base_ifaces)
            verdict = check_verification(inc, snap, self.settings.thresholds)
        except Exception as exc:
            verdict = {"passed": False, "checked_at": now, "metrics": {},
                       "reason": f"Fresh telemetry unavailable or invalid ({type(exc).__name__})"}
        now = self.db.clock.now()
        self.db.audit("verify", "ENGINE", "fresh_telemetry_verified", incident_id=incident_id,
                      ok=verdict["passed"], detail=verdict)

        if verdict["passed"]:
            mttr_s = round(now - inc["detected_at"], 2)
            res_mode = "APPROVED" if inc.get("risk") == Risk.HIGH.value else "AUTO"
            self.db.update_incident(
                incident_id,
                status=Status.RESOLVED.value,
                verified_at=now,
                closed_at=now,
                mttr_s=mttr_s,
                verify_result=verdict,
                resolution=res_mode,
            )
            self.db.enqueue("RESOLVED", incident_id, {
                "incident_id": incident_id,
                "device": inc["device"],
                "issue_type": inc["issue_type"],
                "interface": inc["interface"],
                "playbook_id": inc["playbook_id"],
                "resolution": res_mode,
                "mttr_s": mttr_s,
                "verify_reason": verdict["reason"],
            })
            self.db.audit("resolve", "ENGINE", "incident_resolved", incident_id=incident_id,
                          detail={"mttr_s": mttr_s, "resolution": res_mode})
            return self.db.incident(incident_id)

        return self.failed_change(incident_id, verdict)

    def failed_change(self, incident_id: int, verdict: dict) -> dict:
        inc = self.db.incident(incident_id)
        now = self.db.clock.now()
        self.db.update_incident(incident_id, status=Status.ROLLED_BACK.value)
        rb_info: dict[str, Any] = {"ok": False}
        if inc.get("backup_id"):
            try:
                rb_info = self.tools.rollback_config(
                    inc["device"], int(inc["backup_id"]), incident_id=incident_id
                )
            except Exception as e:
                rb_info = {"ok": False, "error": type(e).__name__}
        self.db.enqueue("ROLLBACK", incident_id, {
            "incident_id": incident_id,
            "device": inc["device"],
            "playbook_id": inc["playbook_id"],
            "verify_reason": verdict["reason"],
            "rollback": rb_info,
        })
        outcome = ("auto-rollback executed (hash_verified=True)" if rb_info.get("hash_verified")
                   else "auto-rollback FAILED or unverified. Manual recovery required")
        reason = f"Post-fix verification failed ({verdict['reason']}). {outcome}."
        self.db.update_incident(incident_id, verified_at=now, verify_result={**verdict, "rollback": rb_info})
        return self.escalate(incident_id, reason=reason)

    def escalate(self, incident_id: int, reason: str) -> dict:
        now = self.db.clock.now()
        inc = self.db.incident(incident_id)
        evidence_rows = self.db.evidence_for(incident_id)
        with self.db.tx() as cur:
            cur.execute("INSERT OR IGNORE INTO fault_holds VALUES (?,?,?)",
                        (inc["device"], inc["issue_type"], inc["interface"] or ""))
        self.db.update_incident(
            incident_id,
            status=Status.ESCALATED.value,
            closed_at=now,
            resolution="ESCALATED",
            escalation_reason=reason,
        )
        self.db.enqueue("ESCALATION", incident_id, {
            "incident_id": incident_id,
            "device": inc["device"],
            "ip": inc["ip"],
            "issue_type": inc["issue_type"],
            "interface": inc["interface"],
            "root_cause_category": inc.get("root_cause_category"),
            "root_cause": inc.get("root_cause"),
            "playbook_id": inc.get("playbook_id"),
            "reason": reason,
            "evidence_count": len(evidence_rows),
        })
        self.db.audit("escalate", "ENGINE", "escalated_to_human", incident_id=incident_id,
                      ok=False, detail={"reason": reason})
        return self.db.incident(incident_id)

    def resolve_escalated(
        self, incident_id: int, operator: str = "operator", channel: str = "dashboard"
    ) -> tuple[bool, dict]:
        """Verify fresh telemetry after a human operator repairs an escalated incident."""
        inc = self.db.incident(incident_id)
        if inc["status"] != Status.ESCALATED.value:
            return False, {"passed": False, "reason": f"Incident #{incident_id} is {inc['status']}, not ESCALATED"}

        base_snap = self.collector.poll_device(inc["device"], incident_id=incident_id)
        base_ifaces = {
            k: {c: v[c] for c in ("in_pkts", "out_pkts", "in_errors", "out_errors", "crc", "late_collisions", "out_drops")}
            for k, v in base_snap.interfaces.items()
        }
        self.db.clock.sleep(1.0)
        fresh_snap = self.collector.poll_device(inc["device"], incident_id=incident_id)
        window_snap = _apply_window_baseline(fresh_snap, base_snap.ts, base_ifaces)
        verdict = check_verification(inc, window_snap, self.settings.thresholds)
        self.db.audit(
            "verify", "OPERATOR", "manual_fix_telemetry_verified",
            incident_id=incident_id, ok=verdict["passed"],
            detail={"by": operator, "channel": channel, **verdict},
        )
        if not verdict["passed"]:
            return False, verdict

        now = self.db.clock.now()
        mttr_s = round(now - inc["detected_at"], 2)
        with self.db.tx() as cur:
            cur.execute(
                "DELETE FROM fault_holds WHERE device=? AND issue_type=? AND interface=?",
                (inc["device"], inc["issue_type"], inc["interface"] or ""),
            )
        prev_verify = _loads(inc.get("verify_result"))
        merged_verify = dict(verdict)
        if isinstance(prev_verify, dict) and "rollback" in prev_verify:
            merged_verify["rollback"] = prev_verify["rollback"]

        self.db.update_incident(
            incident_id,
            status=Status.RESOLVED.value,
            verified_at=now,
            closed_at=now,
            mttr_s=mttr_s,
            verify_result=merged_verify,
            resolution="MANUAL",
        )
        self.db.enqueue("RESOLVED", incident_id, {
            "incident_id": incident_id,
            "device": inc["device"],
            "issue_type": inc["issue_type"],
            "interface": inc["interface"],
            "playbook_id": inc.get("playbook_id") or "OPERATOR_FIX",
            "resolution": "MANUAL",
            "mttr_s": mttr_s,
            "verify_reason": verdict["reason"],
        })
        self.db.audit(
            "resolve", "OPERATOR", "escalated_incident_resolved",
            incident_id=incident_id, detail={"by": operator, "channel": channel, "mttr_s": mttr_s},
        )
        return True, self.db.incident(incident_id)


def _apply_window_baseline(
    snap: DeviceSnapshot, base_at: float, base_ifaces: dict[str, dict]
) -> DeviceSnapshot:
    dt = max(0.0, snap.ts - base_at)
    new_ifaces: dict[str, dict] = {}
    for iname, cur in snap.interfaces.items():
        prev = base_ifaces.get(iname)
        if not prev:
            new_ifaces[iname] = cur
            continue
        item = dict(cur)
        d_in_pkts = max(0, cur["in_pkts"] - prev["in_pkts"])
        d_out_pkts = max(0, cur["out_pkts"] - prev["out_pkts"])
        d_in_err = max(0, cur["in_errors"] - prev["in_errors"])
        d_out_err = max(0, cur["out_errors"] - prev["out_errors"])
        d_out_drops = max(0, cur["out_drops"] - prev["out_drops"])
        bad = d_in_err + d_out_err
        tot = d_in_pkts + d_out_pkts + bad
        out_att = d_out_pkts + d_out_drops
        item["delta"] = {
            "dt": round(dt, 2),
            "in_pkts": d_in_pkts,
            "out_pkts": d_out_pkts,
            "in_errors": d_in_err,
            "out_errors": d_out_err,
            "crc": max(0, cur["crc"] - prev["crc"]),
            "late_collisions": max(0, cur["late_collisions"] - prev["late_collisions"]),
            "out_drops": d_out_drops,
            "loss_pct": round(100.0 * bad / tot, 3) if tot > 0 else 0.0,
            "drop_pct": round(100.0 * d_out_drops / out_att, 3) if out_att > 0 else 0.0,
        }
        new_ifaces[iname] = item
    return DeviceSnapshot(
        ts=snap.ts,
        device=snap.device,
        ip=snap.ip,
        overall_health=snap.overall_health,
        reachability=snap.reachability,
        cpu_pct=snap.cpu_pct,
        memory_pct=snap.memory_pct,
        interfaces=new_ifaces,
    )


def _loads(val: Any) -> Any:
    if isinstance(val, str) and val:
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return val
    return val
