"""Owned-lab SSH driver (Netmiko) and hybrid DNAC-read + SSH-write driver.

Per Agent.md:
  - DNA Center Command Runner is read-only; lab fixes go over SSH.
  - Only devices in WRITE_ALLOWLIST may be modified.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ..parsers import parse_show_interfaces, parse_show_processes_cpu
from ..validation import GuardrailError, driver_show
from .base import DriverError, NetworkDriver
from .dnac_http import DnacHttpDriver


class SshLabDriver(NetworkDriver):
    """Direct SSH driver for a local fault-injection lab (Containerlab / CML / GNS3)."""

    def __init__(
        self,
        inventory_path: str,
        username: str = "",
        password: str = "",
        write_allowlist: list[str] | None = None,
        connect_fn: Any = None,
        timeout_s: float = 15,
        retries: int = 1,
    ):
        super().__init__(write_allowlist=write_allowlist)
        self.inventory_path = Path(inventory_path)
        self.username = username
        self.password = password
        self.timeout_s = timeout_s
        self.retries = retries
        self._connect_fn = connect_fn
        self.inventory = self._load_inventory()

    def _load_inventory(self) -> dict[str, dict]:
        if not self.inventory_path.exists():
            return {}
        raw = json.loads(self.inventory_path.read_text(encoding="utf-8"))
        return {d["name"]: d for d in raw.get("devices", [])}

    def _connect(self, device: str):
        info = self.inventory.get(device)
        if not info:
            raise DriverError(f"Device '{device}' not found in {self.inventory_path}")
        params = {
            "device_type": info.get("device_type", "cisco_ios"),
            "host": info["ip"],
            "port": int(info.get("ssh_port", 22)),
            "username": self.username,
            "password": self.password,
            "fast_cli": False, "ssh_strict": True, "system_host_keys": True,
            "conn_timeout": self.timeout_s, "banner_timeout": self.timeout_s,
            "auth_timeout": self.timeout_s, "read_timeout_override": self.timeout_s,
        }
        connect = self._connect_fn
        if connect is None:
            from netmiko import ConnectHandler
            connect = ConnectHandler
        # Retry connection setup only. Never replay commands after an uncertain write.
        for attempt in range(self.retries + 1):
            try:
                return connect(**params)
            except (OSError, TimeoutError):
                if attempt == self.retries:
                    raise DriverError("SSH connection unavailable") from None
                time.sleep(0.15 * 2 ** attempt)

    def get_devices(self) -> list[dict]:
        return [
            {
                "id": d.get("uuid", name),
                "hostname": name,
                "managementIpAddress": d["ip"],
                "role": d.get("role", "UNKNOWN"),
                "platformId": d.get("platform", "C9KV"),
            }
            for name, d in self.inventory.items()
        ]

    def get_device_health(self) -> list[dict]:
        out = []
        for name, d in self.inventory.items():
            cpu_txt = self.run_show(name, "show processes cpu sorted")
            parsed = parse_show_processes_cpu(cpu_txt)
            if not parsed.get("observed"):
                raise DriverError("Missing SSH CPU telemetry")
            cpu = float(parsed["five_sec"])
            cpu_h = 10 if cpu < 70 else 6 if cpu < 85 else 2
            out.append({
                "name": name,
                "ipAddress": d["ip"],
                "uuid": d.get("uuid", name),
                "overallHealth": cpu_h * 10,
                "cpuUtilization": cpu,
                "cpuHealth": cpu_h,
                "memoryUtilization": 55.0,
                "reachabilityHealth": "REACHABLE",
            })
        return out

    def get_interfaces(self, device: str) -> list[dict]:
        parsed = parse_show_interfaces(self.run_show(device, "show interfaces"))
        return [
            {
                "portName": p["name"],
                "description": p["description"],
                "status": p["oper_status"],
                "adminStatus": p["admin_status"],
                "speed": str(p["speed_mbps"] * 1000),
                "duplex": "FullDuplex" if p["duplex"] == "full" else "HalfDuplex",
            }
            for p in parsed.values()
        ]

    def get_topology(self) -> dict:
        if not self.inventory_path.exists():
            return {"nodes": [], "links": []}
        raw = json.loads(self.inventory_path.read_text(encoding="utf-8"))
        nodes = [
            {"id": d.get("uuid", d["name"]), "label": d["name"], "ip": d["ip"], "role": d.get("role", "UNKNOWN")}
            for d in raw.get("devices", [])
        ]
        return {"nodes": nodes, "links": raw.get("links", [])}

    def run_show(self, device: str, command: str) -> str:
        try:
            command = driver_show(command)
        except GuardrailError:
            raise DriverError("Read-only command refused") from None
        with self._connect(device) as conn:
            return conn.send_command(command.strip())

    def run_write_exec(self, device: str, commands: list[str]) -> str:
        self.check_write_allowed(device)
        outputs = []
        with self._connect(device) as conn:
            for cmd in commands:
                out = conn.send_command_timing(cmd)
                if "Destination filename" in out or "[confirm]" in out or "proceed" in out.lower():
                    out += conn.send_command_timing("\n")
                if "% Invalid" in out or "%Error" in out:
                    raise DriverError("SSH exec rejected")
                outputs.append(out)
        return "\n".join(outputs)

    def run_write_config(self, device: str, lines: list[str]) -> str:
        self.check_write_allowed(device)
        clean = [l for l in lines if l.strip().lower() != "end"]
        with self._connect(device) as conn:
            out = conn.send_config_set(clean)
            if any(marker in out for marker in ("% Invalid", "%Error", "% Incomplete", "% Ambiguous", "% Authorization")):
                raise DriverError("SSH config rejected")
            return out


class HybridDnacSshDriver(NetworkDriver):
    """Reads telemetry & Command Runner via Cisco DNAC; writes fixes via SSH to owned lab devices."""

    def __init__(self, dnac: DnacHttpDriver, ssh: SshLabDriver):
        super().__init__(write_allowlist=list(ssh.write_allowlist))
        self.dnac = dnac
        self.ssh = ssh

    def close(self) -> None:
        self.dnac.close()

    def get_devices(self) -> list[dict]:
        return self.dnac.get_devices()

    def get_device_health(self) -> list[dict]:
        return self.dnac.get_device_health()

    def get_interfaces(self, device: str) -> list[dict]:
        return self.dnac.get_interfaces(device)

    def get_topology(self) -> dict:
        return self.dnac.get_topology()

    def run_show(self, device: str, command: str) -> str:
        if command == "show running-config":
            return self.ssh.run_show(device, command)
        return self.dnac.run_show(device, command)

    def run_write_exec(self, device: str, commands: list[str]) -> str:
        return self.ssh.run_write_exec(device, commands)

    def run_write_config(self, device: str, lines: list[str]) -> str:
        return self.ssh.run_write_config(device, lines)
