"""Telemetry Collector.

Polls device health and interface counters exclusively through the MCP
read-only tools, computes per-interval counter deltas (errors, drops, loss %,
drop %), and persists samples to SQLite for the dashboard and verifier.
"""
from __future__ import annotations

from dataclasses import dataclass

from .clock import Clock
from .db import Database
from .mcp_server import NetworkTools


@dataclass
class DeviceSnapshot:
    ts: float
    device: str
    ip: str
    overall_health: int
    reachability: str
    cpu_pct: float
    memory_pct: float
    interfaces: dict[str, dict]       # parsed counters + `delta` dict per interface


class TelemetryCollector:
    def __init__(self, tools: NetworkTools, db: Database, clock: Clock | None = None):
        self.tools = tools
        self.db = db
        self.clock = clock or db.clock
        self._prev: dict[tuple[str, str], tuple[float, dict]] = {}
        self._peers: dict[tuple[str, str], tuple[str, str]] | None = None

    def peer_map(self, refresh: bool = False) -> dict[tuple[str, str], tuple[str, str]]:
        if self._peers is None or refresh:
            topo = self.tools.get_topology()
            id_to_name = {n["id"]: n["label"] for n in topo.get("nodes", [])}
            peers: dict[tuple[str, str], tuple[str, str]] = {}
            for link in topo.get("links", []):
                src = id_to_name.get(link.get("source"))
                dst = id_to_name.get(link.get("target"))
                sp = link.get("startPortName")
                ep = link.get("endPortName")
                if src and dst and sp and ep:
                    peers[(src, sp)] = (dst, ep)
                    peers[(dst, ep)] = (src, sp)
            self._peers = peers
        return self._peers

    def poll_all(self) -> dict[str, DeviceSnapshot]:
        ts = self.clock.now()
        health_rows = self.tools.get_device_health()
        snapshots: dict[str, DeviceSnapshot] = {}
        for h in health_rows:
            name = h.get("name", "unknown")
            counters = self.tools.get_interface_counters(name)
            enriched = self._enrich_with_deltas(name, ts, counters)
            snap = DeviceSnapshot(
                ts=ts,
                device=name,
                ip=h.get("ipAddress", "0.0.0.0"),
                overall_health=int(h.get("overallHealth", 100)),
                reachability=h.get("reachabilityHealth", "REACHABLE"),
                cpu_pct=float(h.get("cpuUtilization", h.get("cpuUlitilization", 0.0)) or 0.0),
                memory_pct=float(h.get("memoryUtilization", 0.0) or 0.0),
                interfaces=enriched,
            )
            self.db.add_sample(
                ts=ts,
                device=snap.device,
                ip=snap.ip,
                overall_health=snap.overall_health,
                reachability=snap.reachability,
                cpu_pct=snap.cpu_pct,
                memory_pct=snap.memory_pct,
                interfaces=snap.interfaces,
            )
            snapshots[name] = snap
        return snapshots

    def poll_device(self, device: str, incident_id: int | None = None) -> DeviceSnapshot:
        """Poll a single device with fresh telemetry (used by the Verifier)."""
        ts = self.clock.now()
        health_rows = self.tools.get_device_health(incident_id=incident_id)
        h = next((r for r in health_rows if r.get("name") == device), None)
        if h is None:
            raise KeyError(f"Device '{device}' missing from device-health response")
        if h.get("reachabilityHealth") != "REACHABLE":
            raise ValueError("Device reachability unconfirmed")
        cpu = float(h.get("cpuUtilization", h.get("cpuUlitilization", -1)))
        if not 0 <= cpu <= 100:
            raise ValueError("Invalid device CPU telemetry")
        counters = self.tools.get_interface_counters(device, incident_id=incident_id)
        enriched = self._enrich_with_deltas(device, ts, counters)
        snap = DeviceSnapshot(
            ts=ts,
            device=device,
            ip=h.get("ipAddress", "0.0.0.0"),
            overall_health=int(h.get("overallHealth", 100)),
            reachability=h.get("reachabilityHealth", "REACHABLE"),
            cpu_pct=float(h.get("cpuUtilization", h.get("cpuUlitilization", 0.0)) or 0.0),
            memory_pct=float(h.get("memoryUtilization", 0.0) or 0.0),
            interfaces=enriched,
        )
        self.db.add_sample(
            ts=ts,
            device=snap.device,
            ip=snap.ip,
            overall_health=snap.overall_health,
            reachability=snap.reachability,
            cpu_pct=snap.cpu_pct,
            memory_pct=snap.memory_pct,
            interfaces=snap.interfaces,
        )
        return snap

    def _enrich_with_deltas(self, device: str, ts: float, counters: dict[str, dict]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for iname, cur in counters.items():
            key = (device, iname)
            prev_entry = self._prev.get(key)
            item = dict(cur)
            if prev_entry is None:
                # First observation: use cumulative counters only if non-zero
                dt = 0.0
                d_in_pkts = cur["in_pkts"]
                d_out_pkts = cur["out_pkts"]
                d_in_err = cur["in_errors"]
                d_out_err = cur["out_errors"]
                d_out_drops = cur["out_drops"]
                d_crc = cur["crc"]
                d_late_col = cur["late_collisions"]
            else:
                prev_ts, prev = prev_entry
                dt = max(0.0, ts - prev_ts)
                d_in_pkts = max(0, cur["in_pkts"] - prev["in_pkts"])
                d_out_pkts = max(0, cur["out_pkts"] - prev["out_pkts"])
                d_in_err = max(0, cur["in_errors"] - prev["in_errors"])
                d_out_err = max(0, cur["out_errors"] - prev["out_errors"])
                d_out_drops = max(0, cur["out_drops"] - prev["out_drops"])
                d_crc = max(0, cur["crc"] - prev["crc"])
                d_late_col = max(0, cur["late_collisions"] - prev["late_collisions"])

            bad = d_in_err + d_out_err
            tot_pkts = d_in_pkts + d_out_pkts + bad
            loss_pct = round(100.0 * bad / tot_pkts, 3) if tot_pkts > 0 else 0.0

            out_attempt = d_out_pkts + d_out_drops
            drop_pct = round(100.0 * d_out_drops / out_attempt, 3) if out_attempt > 0 else 0.0

            item["delta"] = {
                "dt": round(dt, 2),
                "in_pkts": d_in_pkts,
                "out_pkts": d_out_pkts,
                "in_errors": d_in_err,
                "out_errors": d_out_err,
                "crc": d_crc,
                "late_collisions": d_late_col,
                "out_drops": d_out_drops,
                "loss_pct": loss_pct,
                "drop_pct": drop_pct,
            }
            out[iname] = item
            self._prev[key] = (ts, cur)
        return out
