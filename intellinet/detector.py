"""Windowed, topology-aware Issue Detector for the 4 target issue classes:
  1. HIGH_CPU
  2. PACKET_LOSS
  3. INTERFACE_FAILURE
  4. CONGESTION
"""
from __future__ import annotations

from dataclasses import dataclass

from .collector import DeviceSnapshot
from .config import Thresholds
from .db import Database
from .models import IssueType, Status


@dataclass
class CandidateFault:
    device: str
    ip: str
    issue_type: IssueType
    interface: str | None
    trigger: dict


class IssueDetector:
    def __init__(self, db: Database, thresholds: Thresholds, mode: str = "closed_loop"):
        self.db = db
        self.thresholds = thresholds
        self.mode = mode
        self._streaks: dict[tuple[str, str, str | None], int] = {}
        self._seen_up: set[tuple[str, str]] = set()

    def evaluate(
        self,
        snapshots: dict[str, DeviceSnapshot],
        peers: dict[tuple[str, str], tuple[str, str]] | None = None,
        fault_hints: dict[tuple[str, str, str | None], tuple[float, str]] | None = None,
    ) -> list[int]:
        """Inspect a poll round, advance window streaks, and open incidents.

        `fault_hints` is optional metadata `{(device, issue_type, iface): (injected_at, ground_truth)}`
        supplied only by the evaluation harness so `detection_time_s` is exact.
        """
        peers = peers or {}
        fault_hints = fault_hints or {}
        active_keys: set[tuple[str, str, str | None]] = set()
        candidates: list[CandidateFault] = []

        for dev_name, snap in snapshots.items():
            # Track ports that have ever been seen operationally up
            for iname, ic in snap.interfaces.items():
                if ic["oper_status"] == "up":
                    self._seen_up.add((dev_name, iname))

            # 1. HIGH_CPU
            if snap.cpu_pct >= self.thresholds.cpu_high_pct:
                candidates.append(CandidateFault(
                    device=dev_name,
                    ip=snap.ip,
                    issue_type=IssueType.HIGH_CPU,
                    interface=None,
                    trigger={"cpu_pct": snap.cpu_pct, "threshold": self.thresholds.cpu_high_pct},
                ))

            for iname, ic in snap.interfaces.items():
                delta = ic["delta"]
                # 2. INTERFACE_FAILURE
                if self._is_failed_interface(dev_name, iname, ic, snapshots, peers):
                    candidates.append(CandidateFault(
                        device=dev_name,
                        ip=snap.ip,
                        issue_type=IssueType.INTERFACE_FAILURE,
                        interface=iname,
                        trigger={
                            "admin_status": ic["admin_status"],
                            "oper_status": ic["oper_status"],
                            "status_reason": ic["status_reason"],
                            "description": ic["description"],
                        },
                    ))
                    continue

                if ic["oper_status"] != "up":
                    continue

                # 3. PACKET_LOSS
                bad_pkts = delta["in_errors"] + delta["out_errors"]
                if bad_pkts > 0 and delta["loss_pct"] >= self.thresholds.loss_pct:
                    candidates.append(CandidateFault(
                        device=dev_name,
                        ip=snap.ip,
                        issue_type=IssueType.PACKET_LOSS,
                        interface=iname,
                        trigger={
                            "loss_pct": delta["loss_pct"],
                            "in_errors_delta": delta["in_errors"],
                            "out_errors_delta": delta["out_errors"],
                            "crc_delta": delta["crc"],
                            "late_collisions_delta": delta["late_collisions"],
                            "duplex": ic["duplex"],
                        },
                    ))

                # 4. CONGESTION
                is_congested = delta["out_drops"] > 0 and (
                    delta["drop_pct"] >= self.thresholds.congestion_drop_pct
                    or ic["util_pct"] >= self.thresholds.congestion_util_pct
                )
                if is_congested:
                    candidates.append(CandidateFault(
                        device=dev_name,
                        ip=snap.ip,
                        issue_type=IssueType.CONGESTION,
                        interface=iname,
                        trigger={
                            "util_pct": ic["util_pct"],
                            "drop_pct": delta["drop_pct"],
                            "out_drops_delta": delta["out_drops"],
                            "speed_mbps": ic["speed_mbps"],
                        },
                    ))

        # A persistent fault belongs to its human owner until a healthy observation.
        held = set()
        for row in self.db.query("SELECT * FROM fault_holds"):
            dev, issue, port = row["device"], row["issue_type"], row["interface"]
            key = (dev, issue, port or None)
            held.add(key)
            if dev not in snapshots or any((c.device, c.issue_type.value, c.interface) == key for c in candidates):
                continue
            if port and snapshots[dev].interfaces.get(port, {}).get("oper_status") != "up":
                continue
            if snapshots[dev].reachability != "REACHABLE":
                continue
            with self.db.tx() as cur:
                cur.execute("DELETE FROM fault_holds WHERE device=? AND issue_type=? AND interface=?",
                            (dev, issue, port))

        created_ids: list[int] = []
        for cand in candidates:
            key = (cand.device, cand.issue_type.value, cand.interface)
            if key in held:
                continue
            active_keys.add(key)
            self._streaks[key] = self._streaks.get(key, 0) + 1
            if self._streaks[key] < self.thresholds.consecutive_polls:
                continue
            if self.db.active_incident(cand.device, cand.issue_type.value, cand.interface):
                continue
            hint = fault_hints.get(key) or fault_hints.get((cand.device, cand.issue_type.value, None))
            inj_at, truth = hint if hint else (None, None)
            ts = snapshots[cand.device].ts
            iid = self.db.create_incident(
                device=cand.device,
                ip=cand.ip,
                issue_type=cand.issue_type.value,
                interface=cand.interface,
                status=Status.OPEN.value,
                trigger=cand.trigger,
                detected_at=ts,
                mode=self.mode,
                fault_injected_at=inj_at,
                ground_truth_cause=truth,
            )
            self.db.audit(
                "detect", "DETECTOR", "incident_opened", incident_id=iid,
                detail={"device": cand.device, "issue_type": cand.issue_type.value,
                        "interface": cand.interface, "trigger": cand.trigger},
            )
            created_ids.append(iid)

        # Reset streaks for keys that returned to normal
        for key in list(self._streaks):
            if key not in active_keys:
                del self._streaks[key]

        return created_ids

    def _is_failed_interface(
        self,
        device: str,
        iname: str,
        ic: dict,
        snapshots: dict[str, DeviceSnapshot],
        peers: dict[tuple[str, str], tuple[str, str]],
    ) -> bool:
        if ic["oper_status"] == "up":
            return False
        reason = ic["status_reason"]
        if reason == "err-disabled":
            return True
        is_provisioned = (
            bool(ic["description"])
            or (device, iname) in self._seen_up
            or (device, iname) in peers
        )
        if not is_provisioned:
            # Unused port left administratively shut from baseline
            return False

        # Topology root-cause correlation: if this link end is admin-UP 'notconnect'
        # only because the neighbor port is admin-DOWN or err-disabled, let the
        # neighbor port own the single root-cause incident.
        peer = peers.get((device, iname))
        if peer and ic["admin_status"] == "UP" and reason == "notconnect":
            p_dev, p_port = peer
            p_snap = snapshots.get(p_dev)
            if p_snap and p_port in p_snap.interfaces:
                p_ic = p_snap.interfaces[p_port]
                if p_ic["admin_status"] == "DOWN" or p_ic["status_reason"] == "err-disabled":
                    return False
                # If both ends are admin-UP notconnect (broken cable), report on the
                # lexicographically smaller endpoint so only one link ticket opens.
                if p_ic["oper_status"] == "down" and (device, iname) > (p_dev, p_port):
                    return False
        return True
