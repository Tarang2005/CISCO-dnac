"""Simulated network: devices, interfaces, counters and fault physics.

This is not a static JSON mock. Each fault changes device *state*, and the
metrics (CPU, counters, drops, errors, link state) are derived from state.
A correct fix changes state so the symptoms disappear; a wrong fix does not,
so the verifier and rollback paths are exercised honestly.
"""
from __future__ import annotations

import hashlib
import math
import uuid as uuidlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from ..causes import ROOT_CAUSES

COUNTERS = (
    "in_pkts", "in_bytes", "in_errors", "crc", "runts",
    "out_pkts", "out_bytes", "out_errors", "late_collisions", "out_drops",
    "policy_drops", "resets",
)
PKT_BYTES = 800
PPS_PER_MBPS = 1e6 / (PKT_BYTES * 8)   # 156.25

SHAPE_POLICY = "INTELLINET-SHAPE-BULK"
COPP_POLICY = "INTELLINET-COPP"
DEFINED_POLICIES = {SHAPE_POLICY, COPP_POLICY}
BULK_CAP_PCT = 0.15                  # shaping policy polices bulk to 15% of link

BASE_PROCESSES = [
    ("IOSD ipc task", 2.1), ("ARP Input", 0.4), ("IP Input", 1.2), ("Logger", 0.1),
    ("SNMP ENGINE", 0.6), ("Check heaps", 0.3), ("HTTP CORE", 0.2), ("Spanning Tree", 0.5),
    ("CDP Protocol", 0.1), ("OSPF-1 Hello", 0.1),
]


def _mac(seed: str) -> str:
    h = hashlib.md5(seed.encode()).hexdigest()
    return f"5254.00{h[0:2]}.{h[2:6]}"


@dataclass
class Iface:
    name: str
    mac: str
    description: str = ""
    neighbor: str | None = None           # "dist1 GigabitEthernet1/0/2" | "host-sw1-5"
    neighbor_device: str | None = None    # network-device name if it is an inter-device link
    neighbor_port: str | None = None
    port_mode: str = "access"
    max_speed: int = 1000
    # running config
    shutdown: bool = False
    speed_cfg: str = "auto"
    duplex_cfg: str = "auto"
    policy_out: str | None = None
    # physical / fault state
    phys_ok: bool = True
    bad_cable: bool = False
    err_disabled: str | None = None
    errdisable_persistent: bool = False
    rearm_at: float | None = None
    remote_up: bool = True                # far end of an inter-device link is up
    # traffic model
    base_in_pps: float = 1500.0
    base_out_mbps: float = 8.0
    bulk_mbps: float = 0.0
    counters: dict = field(default_factory=lambda: dict.fromkeys(COUNTERS, 0.0))
    last_change: float = 0.0

    @property
    def connected(self) -> bool:
        return self.neighbor is not None

    @property
    def is_uplink(self) -> bool:
        return self.neighbor_device is not None

    @property
    def local_ok(self) -> bool:
        return self.connected and not self.shutdown and self.phys_ok and self.err_disabled is None

    @property
    def oper_up(self) -> bool:
        return self.local_ok and self.remote_up

    @property
    def speed(self) -> int:
        return self.max_speed if self.speed_cfg == "auto" else int(self.speed_cfg)

    @property
    def duplex(self) -> str:
        return "half" if self.duplex_cfg == "half" else "full"

    @property
    def duplex_mismatch(self) -> bool:
        return self.duplex_cfg == "half"   # peers run auto -> full

    @property
    def status_reason(self) -> str:
        if self.shutdown:
            return "disabled"
        if self.err_disabled:
            return "err-disabled"
        if not self.connected or not self.phys_ok or not self.remote_up:
            return "notconnect"
        return "connected"

    def rates(self) -> dict:
        """Per-second rates for the current state."""
        r = dict.fromkeys(COUNTERS, 0.0)
        r["out_mbps"] = r["in_mbps"] = r["util_pct"] = 0.0
        if not self.oper_up:
            return r
        in_pps = self.base_in_pps
        bulk = self.bulk_mbps
        if self.policy_out == SHAPE_POLICY and bulk > 0:
            allowed = min(bulk, BULK_CAP_PCT * self.speed)
            r["policy_drops"] = (bulk - allowed) * PPS_PER_MBPS
            bulk = allowed
        offered = self.base_out_mbps + bulk
        delivered = min(offered, float(self.speed))
        r["out_mbps"] = delivered
        r["util_pct"] = 100.0 * delivered / self.speed
        r["out_pkts"] = delivered * PPS_PER_MBPS
        r["out_bytes"] = r["out_pkts"] * PKT_BYTES
        r["out_drops"] = (offered - delivered) * PPS_PER_MBPS
        r["in_mbps"] = in_pps * PKT_BYTES * 8 / 1e6
        if self.duplex_mismatch:
            r["late_collisions"] = 0.06 * r["out_pkts"]
            r["out_errors"] = r["late_collisions"]
            r["runts"] = 0.02 * in_pps
            r["crc"] = 0.015 * in_pps
            r["in_errors"] = r["runts"] + r["crc"]
        if self.bad_cable:
            r["crc"] += 0.05 * in_pps
            r["in_errors"] += 0.05 * in_pps
        good_in = in_pps - r["in_errors"]
        r["in_pkts"] = good_in
        r["in_bytes"] = good_in * PKT_BYTES
        return r

    def integrate(self, dt: float) -> None:
        if dt <= 0:
            return
        rates = self.rates()
        for k in COUNTERS:
            self.counters[k] += rates[k] * dt

    def loss_pct(self) -> float:
        r = self.rates()
        bad = r["in_errors"] + r["out_errors"]
        total = r["in_pkts"] + r["out_pkts"] + bad
        return 100.0 * bad / total if total else 0.0


@dataclass
class Device:
    name: str
    ip: str
    role: str                         # ACCESS | DISTRIBUTION
    uuid: str
    serial: str
    mac: str
    platform: str = "C9KV-UADP-8P"
    model: str = "Cisco Catalyst 9000 UADP 8 Port Virtual Switch"
    os_version: str = "17.12.1prd9"
    cpu_base: float = 9.0
    memory_pct: float = 62.0
    ifaces: dict[str, Iface] = field(default_factory=dict)
    debugs: set[str] = field(default_factory=set)
    cp_flood_pps: float = 0.0
    cp_flood_iface: str | None = None
    runaway_process: str | None = None
    copp_input: str | None = None
    flash: dict[str, str] = field(default_factory=dict)
    logs: list[tuple[float, str]] = field(default_factory=list)
    last_tick: float = 0.0

    # ── CPU model ────────────────────────────────────────────────────────
    def processes(self, now: float) -> list[tuple[str, float]]:
        procs = {name: pct for name, pct in BASE_PROCESSES}
        if self.debugs:
            procs["Logger"] += 48.0
            procs["IP Input"] += 28.0
        if self.cp_flood_pps > 0:
            procs["ARP Input"] += 4.0 if self.copp_input == COPP_POLICY else 75.0
        if self.runaway_process:
            procs[self.runaway_process] = procs.get(self.runaway_process, 0.0) + 78.0
        jitter = 1.2 * math.sin(now / 7.0 + (sum(self.name.encode()) % 10))
        procs["IOSD ipc task"] = max(0.1, procs["IOSD ipc task"] + jitter)
        return sorted(procs.items(), key=lambda kv: kv[1], reverse=True)

    def cpu_pct(self, now: float) -> float:
        total = self.cpu_base + sum(p for _, p in self.processes(now))
        return round(min(99.0, total), 1)

    # ── time integration ─────────────────────────────────────────────────
    def tick(self, now: float) -> None:
        while self.last_tick < now:
            # split at the next errdisable re-arm so counters stay exact
            next_events = [i.rearm_at for i in self.ifaces.values()
                           if i.rearm_at is not None and i.rearm_at > self.last_tick]
            step_to = min([now] + [t for t in next_events if t <= now])
            dt = step_to - self.last_tick
            for i in self.ifaces.values():
                i.integrate(dt)
            self.last_tick = step_to
            for i in self.ifaces.values():
                if i.rearm_at is not None and i.rearm_at <= self.last_tick:
                    i.rearm_at = None
                    if i.errdisable_persistent and i.oper_up:
                        i.err_disabled = "bpduguard"
                        i.last_change = self.last_tick
                        self.log(self.last_tick, f"%SPANTREE-2-BLOCK_BPDUGUARD: Received BPDU on port {i.name} "
                                                 f"with BPDU Guard enabled. Disabling port.")
                        self.log(self.last_tick, f"%PM-4-ERR_DISABLE: bpduguard error detected on {i.name}, "
                                                 f"putting {i.name} in err-disable state")
            if step_to == now:
                break

    def log(self, ts: float, msg: str) -> None:
        stamp = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%b %d %H:%M:%S.%f")[:-3]
        self.logs.append((ts, f"*{stamp}: {msg}"))
        del self.logs[:-200]

    # ── health (DNAC device-health style) ────────────────────────────────
    def health(self, now: float) -> dict:
        cpu = self.cpu_pct(now)
        cpu_h = 10 if cpu < 70 else 6 if cpu < 85 else 3 if cpu < 95 else 1
        worst_loss = max([i.loss_pct() for i in self.ifaces.values()] or [0.0])
        link_err_h = 10 if worst_loss < 0.1 else 8 if worst_loss < 1 else 6 if worst_loss < 5 else 4
        uplinks = [i for i in self.ifaces.values() if i.is_uplink]
        avail = 100 if all(i.oper_up for i in uplinks) else 0
        mem_h = 10 if self.memory_pct < 80 else 5
        overall = min(cpu_h * 10, mem_h * 10, link_err_h * 10, avail)
        return {
            "name": self.name,
            "model": self.model,
            "osVersion": self.os_version,
            "ipAddress": self.ip,
            "macAddress": self.mac.upper(),
            "uuid": self.uuid,
            "deviceFamily": "SWITCHES_AND_HUBS",
            "deviceType": self.model,
            "location": "",
            "overallHealth": overall,
            "issueCount": int(overall < 100),
            "cpuUtilization": cpu,
            "cpuUlitilization": cpu,          # DNAC really ships this typo
            "cpuHealth": cpu_h,
            "memoryUtilization": self.memory_pct,
            "memoryUtilizationHealth": mem_h,
            "interfaceLinkErrHealth": link_err_h,
            "interDeviceLinkAvailHealth": avail,
            "reachabilityHealth": "REACHABLE",  # out-of-band management
        }


@dataclass
class Fault:
    id: str
    device: str
    issue_type: str
    cause: str
    interface: str | None
    injected_at: float
    params: dict


class Network:
    """The whole simulated network plus fault injection."""

    def __init__(self, clock: Callable[[], float]):
        self.clock = clock
        self.devices: dict[str, Device] = {}
        self.faults: list[Fault] = []
        self.build_default_topology()

    # ── topology ─────────────────────────────────────────────────────────
    def build_default_topology(self) -> None:
        now = self.clock()
        self.devices.clear()
        self.faults.clear()
        dist = self._new_device("dist1", "10.10.20.170", "DISTRIBUTION", now)
        for n in range(1, 5):
            sw = self._new_device(f"sw{n}", f"10.10.20.{174 + n}", "ACCESS", now)
            up = sw.ifaces["GigabitEthernet1/0/1"]
            dport = dist.ifaces[f"GigabitEthernet1/0/{n}"]
            up.neighbor, up.neighbor_device, up.neighbor_port = f"dist1 {dport.name}", "dist1", dport.name
            up.description, up.port_mode = f"UPLINK to dist1 {dport.name}", "trunk"
            up.base_in_pps, up.base_out_mbps = 40_000.0, 600.0
            dport.neighbor, dport.neighbor_device, dport.neighbor_port = f"{sw.name} {up.name}", sw.name, up.name
            dport.description, dport.port_mode = f"DOWNLINK to {sw.name} {up.name}", "trunk"
            dport.base_in_pps, dport.base_out_mbps = 90_000.0, 250.0
            for p in range(5, 9):
                host = sw.ifaces[f"GigabitEthernet1/0/{p}"]
                host.neighbor = f"host-{sw.name}-{p}"
                host.description = f"host-{sw.name}-{p}"
        # unused ports are shut, as on a hardened switch
        for dev in self.devices.values():
            for i in dev.ifaces.values():
                if not i.connected:
                    i.shutdown = True

    def _new_device(self, name: str, ip: str, role: str, now: float) -> Device:
        dev = Device(
            name=name, ip=ip, role=role,
            uuid=str(uuidlib.uuid5(uuidlib.NAMESPACE_DNS, f"intellinet.{name}")),
            serial="9" + hashlib.md5(name.encode()).hexdigest()[:10].upper(),
            mac=_mac(name), last_tick=now,
            cpu_base=7.0 + (int(hashlib.md5(name.encode()).hexdigest(), 16) % 5),
        )
        for p in range(1, 9):
            nm = f"GigabitEthernet1/0/{p}"
            dev.ifaces[nm] = Iface(name=nm, mac=_mac(name + nm), last_change=now)
        self.devices[name] = dev
        return dev

    # ── access helpers ───────────────────────────────────────────────────
    def device(self, name: str) -> Device:
        if name not in self.devices:
            raise KeyError(f"unknown device {name}")
        self.tick_all()
        return self.devices[name]

    def sync_links(self) -> None:
        """Propagate local link state to the far end of inter-device links."""
        now = self.clock()
        for d in self.devices.values():
            for i in d.ifaces.values():
                if not i.neighbor_device or not i.neighbor_port:
                    continue
                peer = self.devices[i.neighbor_device].ifaces[i.neighbor_port]
                if i.remote_up != peer.local_ok:
                    i.remote_up = peer.local_ok
                    i.last_change = now
                    state = "up" if i.oper_up else "down"
                    d.log(now, f"%LINK-3-UPDOWN: Interface {i.name}, changed state to {state}")
                    d.log(now, f"%LINEPROTO-5-UPDOWN: Line protocol on Interface {i.name}, "
                               f"changed state to {state}")

    def device_by_uuid(self, uuid: str) -> Device:
        for d in self.devices.values():
            if d.uuid == uuid:
                return self.device(d.name)
        raise KeyError(f"unknown device uuid {uuid}")

    def tick_all(self) -> None:
        now = self.clock()
        for d in self.devices.values():
            d.tick(now)
        self.sync_links()

    # ── fault injection (lab side) ───────────────────────────────────────
    def inject(self, device: str, issue_type: str, cause: str, interface: str | None = None,
               params: dict | None = None) -> Fault:
        params = params or {}
        if cause not in ROOT_CAUSES.get(issue_type, {}):
            raise ValueError(f"cause {cause} is not valid for {issue_type}")
        allowed = {
            "CONTROL_PLANE_FLOOD": {"pps"}, "RUNAWAY_PROCESS": {"process"},
            "ERR_DISABLED": {"persistent"},
            "BULK_TRAFFIC_UNSHAPED": {"bulk_mbps", "base_out_mbps", "priority_overload"},
        }
        for key, val in params.items():
            if key not in allowed.get(cause, set()):
                raise ValueError("Unknown fault parameter")
            if key in {"persistent", "priority_overload"}:
                if not isinstance(val, bool):
                    raise ValueError("Expected boolean flag")
            elif key == "process":
                if val not in dict(BASE_PROCESSES):
                    raise ValueError("Unsupported process")
            elif type(val) not in (float, int) or not 0 < val <= 10_000_000:
                raise ValueError("Invalid traffic parameter")
        dev = self.device(device)
        now = self.clock()
        iface = None
        if interface:
            iface = dev.ifaces.get(interface)
            if iface is None:
                raise ValueError(f"{device} has no interface {interface}")

        def need_iface(default: str) -> Iface:
            nonlocal iface
            if iface is None:
                iface = dev.ifaces[default]
            return iface

        if cause == "DEBUG_ENABLED":
            dev.debugs.add("ip packet detail")
            dev.log(now, "%SYS-5-CONFIG_I: Configured from console by netadmin on vty0 (10.10.20.50)")
            dev.log(now, "%PARSER-5-CFGLOG_LOGGEDCMD: User:netadmin  logged command:debug ip packet detail")
        elif cause == "CONTROL_PLANE_FLOOD":
            i = need_iface("GigabitEthernet1/0/6")
            dev.cp_flood_pps, dev.cp_flood_iface = float(params.get("pps", 25000)), i.name
            dev.log(now, f"%CPUQ-4-HIGH_RATE: ARP packets punted to CPU at {int(dev.cp_flood_pps)} pps "
                         f"from {i.name}")
            dev.log(now, f"%SW_MATM-4-MACFLAP_NOTIF: Host 0011.2233.4455 in vlan 10 is flapping "
                         f"between port {i.name} and port GigabitEthernet1/0/7")
        elif cause == "RUNAWAY_PROCESS":
            dev.runaway_process = params.get("process", "SNMP ENGINE")
            dev.log(now, "%SYS-3-CPUHOG: Task is running for (2004)msecs, more than (2000)msecs "
                         f"(0/0),process = {dev.runaway_process}")
        elif cause == "ADMIN_SHUTDOWN":
            i = need_iface("GigabitEthernet1/0/5")
            i.shutdown, i.last_change = True, now
            dev.log(now, "%SYS-5-CONFIG_I: Configured from console by netadmin on vty0 (10.10.20.50)")
            dev.log(now, f"%LINK-5-CHANGED: Interface {i.name}, changed state to administratively down")
            dev.log(now, f"%LINEPROTO-5-UPDOWN: Line protocol on Interface {i.name}, changed state to down")
        elif cause == "ERR_DISABLED":
            i = need_iface("GigabitEthernet1/0/7")
            i.err_disabled, i.last_change = "bpduguard", now
            i.errdisable_persistent = bool(params.get("persistent", False))
            dev.log(now, f"%SPANTREE-2-BLOCK_BPDUGUARD: Received BPDU on port {i.name} with BPDU Guard "
                         f"enabled. Disabling port.")
            dev.log(now, f"%PM-4-ERR_DISABLE: bpduguard error detected on {i.name}, putting {i.name} "
                         f"in err-disable state")
        elif cause == "PHYSICAL_LINK_DOWN":
            i = need_iface("GigabitEthernet1/0/8")
            i.phys_ok, i.last_change = False, now
            dev.log(now, f"%LINK-3-UPDOWN: Interface {i.name}, changed state to down")
            dev.log(now, f"%LINEPROTO-5-UPDOWN: Line protocol on Interface {i.name}, changed state to down")
        elif cause == "DUPLEX_MISMATCH":
            i = need_iface("GigabitEthernet1/0/6")
            i.speed_cfg, i.duplex_cfg, i.last_change = "100", "half", now
            dev.log(now, "%SYS-5-CONFIG_I: Configured from console by netadmin on vty0 (10.10.20.50)")
            dev.log(now, f"%CDP-4-DUPLEX_MISMATCH: duplex mismatch discovered on {i.name} (not full duplex), "
                         f"with {i.neighbor} (full duplex).")
        elif cause == "PHYSICAL_MEDIA_ERRORS":
            i = need_iface("GigabitEthernet1/0/5")
            i.bad_cable = True
        elif cause == "BULK_TRAFFIC_UNSHAPED":
            i = need_iface("GigabitEthernet1/0/1")
            i.bulk_mbps = float(params.get("bulk_mbps", 600))
            if params.get("priority_overload"):
                i.base_out_mbps = float(params.get("base_out_mbps", 1100))
        elif cause == "SPEED_MISCONFIG":
            i = need_iface("GigabitEthernet1/0/1")
            i.speed_cfg, i.last_change = "100", now
            dev.log(now, "%SYS-5-CONFIG_I: Configured from console by netadmin on vty0 (10.10.20.50)")
            dev.log(now, f"%LINK-3-UPDOWN: Interface {i.name}, changed state to down")
            dev.log(now, f"%LINK-3-UPDOWN: Interface {i.name}, changed state to up")
        self.sync_links()
        fault = Fault(id=uuidlib.uuid4().hex[:12], device=device, issue_type=issue_type, cause=cause,
                      interface=iface.name if iface else None, injected_at=now, params=params)
        self.faults.append(fault)
        return fault

    def clear_fault(
        self, device: str, issue_type: str | None = None, interface: str | None = None
    ) -> dict:
        """Simulate a human operator repairing an escalated fault on a device/port."""
        dev = self.device(device)
        now = self.clock()
        if issue_type in (None, "HIGH_CPU"):
            dev.runaway_process = None
            dev.debugs.clear()
            dev.cp_flood_pps = 0.0
            dev.cp_flood_iface = None
            dev.log(now, "%SYS-5-OPERATOR_FIX: Operator cleared high-CPU condition")

        targets = (
            [dev.ifaces[interface]]
            if (interface and interface in dev.ifaces)
            else list(dev.ifaces.values())
        )
        if issue_type != "HIGH_CPU":
            for i in targets:
                i.phys_ok = True
                i.bad_cable = False
                i.err_disabled = None
                i.errdisable_persistent = False
                i.rearm_at = None
                if i.connected:
                    i.shutdown = False
                i.speed_cfg = "auto"
                i.duplex_cfg = "auto"
                i.bulk_mbps = 0.0
                if i.is_uplink:
                    i.base_out_mbps = 250.0 if dev.role == "DISTRIBUTION" else 600.0
                else:
                    i.base_out_mbps = 8.0
                i.last_change = now
            dev.log(now, f"%SYS-5-OPERATOR_FIX: Operator repaired {interface or 'interfaces'}")
        self.sync_links()
        return {"ok": True, "device": device, "interface": interface}

    def reset(self) -> None:
        self.build_default_topology()

    # ── DNAC-style views ─────────────────────────────────────────────────
    def topology(self) -> dict:
        self.tick_all()
        nodes = [{
            "id": d.uuid, "label": d.name, "ip": d.ip, "deviceType": d.model,
            "family": "Switches and Hubs", "role": d.role, "platformId": d.platform,
            "nodeType": "device",
        } for d in self.devices.values()]
        links, seen = [], set()
        for d in self.devices.values():
            for i in d.ifaces.values():
                if not i.neighbor_device or not i.neighbor_port:
                    continue
                peer = self.devices[i.neighbor_device]
                key = tuple(sorted([(d.name, i.name), (peer.name, i.neighbor_port)]))
                if key in seen:
                    continue
                seen.add(key)
                pi = peer.ifaces[i.neighbor_port]
                links.append({
                    "id": hashlib.md5(str(key).encode()).hexdigest()[:16],
                    "source": d.uuid, "target": peer.uuid,
                    "startPortName": i.name, "endPortName": pi.name,
                    "linkStatus": "up" if (i.oper_up and pi.oper_up) else "down",
                })
        return {"nodes": nodes, "links": links}
