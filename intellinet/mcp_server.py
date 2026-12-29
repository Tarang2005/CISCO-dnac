"""MCP Server (tool interface to the network — Slide 8 Architecture Diagram).

Exposes two strict groups of tools over the Model Context Protocol (`mcp` SDK):
  1. Read-only tools:
       - `get_device_health`
       - `get_interface_counters`
       - `get_topology`
       - `run_show_command`        (allowlisted `show` commands only)
  2. Guardrail write tools:
       - `backup_running_config`   (saves config to device flash + SQLite SHA-256)
       - `apply_playbook`          (allowlisted playbook IDs only; requires backup + approval if HIGH risk)
       - `rollback_config`         (restores saved config via `configure replace` + verifies SHA-256)

Can run standalone over stdio (`python -m intellinet.mcp_server`) for external
MCP hosts, or in-process through `NetworkTools` / `MCPServer`.
"""
from __future__ import annotations

import hashlib
import json
import uuid
import re
from typing import Any

from mcp.server.mcpserver import MCPServer

from .config import Settings
from .db import Database
from .drivers import NetworkDriver, build_driver
from .models import Risk
from .netutil import canonical_iface
from .parsers import parse_show_interfaces
from .playbooks import CAUSE_TO_PLAYBOOK, PlaybookError, render_playbook_commands

from .validation import GuardrailError, normalize_allowed_show, redact


class NetworkTools:
    """Implementation backing both the MCPServer registration and direct engine calls."""

    def __init__(self, driver: NetworkDriver, db: Database):
        self.driver = driver
        self.db = db

    def _backup(self, device: str, backup_id: int, incident_id: int | None) -> dict:
        row = self.db.get_backup(backup_id) or {}
        if (not row or row["device"] != device or incident_id is None or row["incident_id"] != incident_id
                or not re.fullmatch(rf"flash:intellinet-pre-inc{incident_id}-[a-f0-9]{{12}}\.cfg",
                                    row["device_file"] or "")):
            raise GuardrailError("Missing or unrelated backup")
        return row

    # ── Read-only tools ──────────────────────────────────────────────────
    def get_device_health(self, incident_id: int | None = None) -> list[dict]:
        rows = self.driver.get_device_health()
        self.db.audit("telemetry", "MCP_READ", "get_device_health", incident_id=incident_id,
                      detail={"devices": len(rows)})
        return rows

    def get_interface_counters(self, device: str, incident_id: int | None = None) -> dict[str, dict]:
        raw = redact(self.driver.run_show(device, "show interfaces"))
        parsed = parse_show_interfaces(raw)
        self.db.audit("telemetry", "MCP_READ", "get_interface_counters", incident_id=incident_id,
                      detail={"device": device, "interfaces": len(parsed)})
        return parsed

    def get_topology(self, incident_id: int | None = None) -> dict:
        topo = self.driver.get_topology()
        self.db.audit("evidence", "MCP_READ", "get_topology", incident_id=incident_id,
                      detail={"nodes": len(topo.get("nodes", [])), "links": len(topo.get("links", []))})
        return topo

    def run_show_command(self, device: str, command: str, incident_id: int | None = None) -> str:
        try:
            safe_cmd = normalize_allowed_show(command)
        except GuardrailError:
            self.db.audit("evidence", "MCP_READ", "run_show_command_blocked", incident_id=incident_id,
                          ok=False, detail={"error": "disallowed command"})
            raise
        out = redact(self.driver.run_show(device, safe_cmd))
        self.db.audit("evidence", "MCP_READ", "run_show_command", incident_id=incident_id,
                      detail={"device": device, "command": safe_cmd, "bytes": len(out)})
        return out

    # ── Guardrail write tools ────────────────────────────────────────────
    def backup_running_config(self, device: str, incident_id: int | None = None) -> dict:
        try:
            self.driver.check_write_allowed(device)
            if type(incident_id) is not int or incident_id < 1:
                raise GuardrailError("Backup requires a positive incident ID")
            inc = self.db.get_incident(incident_id)
            if inc and (inc["mode"] != "closed_loop" or inc["device"] != device
                        or inc["status"] not in {"OPEN", "REMEDIATING", "AWAITING_APPROVAL", "DIAGNOSED"}):
                raise GuardrailError("Invalid backup context")
            filename = f"intellinet-pre-inc{incident_id}-{uuid.uuid4().hex[:12]}.cfg"
            copied = self.driver.run_write_exec(device, [f"copy running-config flash:{filename}"])
            if "bytes copied" not in copied.lower() and "[OK]" not in copied:
                raise GuardrailError("Flash copy not confirmed")
            cfg_text = self.driver.run_show(device, "show running-config")
            if not cfg_text.strip().endswith("end") or not re.search(r"(?m)^hostname ", cfg_text):
                raise GuardrailError("Invalid running configuration")
            backup_id = self.db.add_backup(incident_id, device, cfg_text, f"flash:{filename}")
            row = self.db.get_backup(backup_id) or {}
            res = {
                "backup_id": backup_id,
                "device": device,
                "device_file": row["device_file"],
                "sha256": row["sha256"],
            }
            self.db.audit("backup", "MCP_WRITE", "backup_running_config", incident_id=incident_id, detail=res)
            return res
        except Exception as e:
            self.db.audit("backup", "MCP_WRITE", "backup_running_config", incident_id=incident_id,
                          ok=False, detail={"error": type(e).__name__})
            raise

    def apply_playbook(
        self,
        device: str,
        playbook_id: str,
        backup_id: int,
        params: dict[str, Any] | None = None,
        incident_id: int | None = None,
        require_approval: bool = False,
    ) -> dict:
        try:
            self.driver.check_write_allowed(device)
            backup = self._backup(device, backup_id, incident_id)
            try:
                pb, commands = render_playbook_commands(playbook_id, params)
            except PlaybookError as e:
                raise GuardrailError(str(e)) from e
            if pb.mode == "none":
                raise GuardrailError(f"Playbook '{playbook_id}' is escalation-only and makes no device changes")

            from .evidence import EvidenceCollector
            from .safety import assess_risk

            if incident_id is None:
                raise GuardrailError("Incident required")
            inc = self.db.get_incident(incident_id)
            iface = canonical_iface((params or {}).get("interface", ""))
            if inc:
                if inc["device"] != device or inc["mode"] != "closed_loop":
                    raise GuardrailError("Wrong device or mode")
                if inc["playbook_id"]:
                    if (inc["status"] != "REMEDIATING" or inc["backup_id"] != backup_id
                            or inc["playbook_id"] != playbook_id or inc["interface"] != iface
                            or inc["issue_type"] != pb.issue_type
                            or CAUSE_TO_PLAYBOOK.get(inc["root_cause_category"]) != playbook_id
                            or json.loads(inc["playbook_params"]) != (params or {})):
                        raise GuardrailError("Change differs from assessed incident")
                elif inc["status"] != "OPEN" or (iface and iface != inc["interface"]):
                    raise GuardrailError("Wrong incident target")
            role, peer = EvidenceCollector._topology_context(self.driver.get_topology(), device, iface)
            risk, _ = assess_risk(playbook_id, role, peer is not None)
            needs_approval = require_approval or risk == Risk.HIGH or (inc and inc["risk"] == "HIGH")
            current = self.driver.run_show(device, "show running-config")
            if hashlib.sha256(current.encode()).hexdigest() != backup["sha256"]:
                raise GuardrailError("Configuration changed since backup")
            if needs_approval and not self.db.authorized(incident_id):
                raise GuardrailError("Fresh approval required")
            self.db.audit("remediate", "MCP_WRITE", "write_started", incident_id=incident_id,
                          detail={"backup_id": backup_id})
            if pb.mode == "exec":
                output = self.driver.run_write_exec(device, commands)
            else:
                output = self.driver.run_write_config(device, commands)
            res = {"ok": True, "device": device, "playbook_id": playbook_id,
                   "commands": commands, "output": redact(output)}
            self.db.audit("remediate", "MCP_WRITE", "apply_playbook", incident_id=incident_id,
                          detail={"device": device, "playbook_id": playbook_id,
                                  "commands": commands, "backup_id": backup_id})
            return res
        except Exception as e:
            self.db.audit("remediate", "MCP_WRITE", "apply_playbook_blocked", incident_id=incident_id,
                          ok=False, detail={"error": type(e).__name__})
            raise

    def rollback_config(self, device: str, backup_id: int, incident_id: int | None = None) -> dict:
        try:
            self.driver.check_write_allowed(device)
            backup = self._backup(device, backup_id, incident_id)
            inc = self.db.get_incident(incident_id or 0)
            if inc and inc["playbook_id"] and (inc["backup_id"] != backup_id
                    or inc["status"] != "ROLLED_BACK" or inc["device"] != device):
                raise GuardrailError("Invalid rollback context")
            self.driver.run_write_exec(device, [f"configure replace {backup['device_file']} force"])
            current = self.driver.run_show(device, "show running-config")
            sha = hashlib.sha256(current.encode()).hexdigest()
            hash_ok = sha == backup["sha256"]
            res = {"ok": hash_ok, "device": device, "backup_id": backup_id,
                   "hash_verified": hash_ok}
            self.db.audit("rollback", "MCP_WRITE", "rollback_config", incident_id=incident_id,
                          ok=hash_ok, detail=res)
            return res
        except Exception as e:
            self.db.audit("rollback", "MCP_WRITE", "rollback_config", incident_id=incident_id,
                          ok=False, detail={"backup_id": backup_id, "error": type(e).__name__})
            raise


def create_mcp_server(tools: NetworkTools, settings: Settings | None = None) -> MCPServer:
    # Stdio callers may only advance an existing engine plan through the coordinator.
    from .collector import TelemetryCollector
    from .safety import SafetyCoordinator

    settings = settings or Settings()
    db = tools.db
    coordinator = SafetyCoordinator(settings, db, tools, TelemetryCollector(tools, db))

    def plan(device: str, incident_id: int | None, *, verifying: bool = False) -> dict:
        inc = db.get_incident(incident_id or 0)
        if (settings.mode != "closed_loop" or not inc or inc["mode"] != "closed_loop"
                or inc["device"] != device or not inc["playbook_id"] or not inc["risk"]
                or (verifying and inc["status"] != "VERIFYING")
                or (not verifying and not coordinator.can_execute(inc))):
            db.audit("risk_gate", "MCP_WRITE", "invalid_plan", incident_id=incident_id, ok=False)
            raise GuardrailError("No authorized engine plan for this operation")
        return inc

    mcp = MCPServer("intellinet-network-mcp")

    @mcp.tool()
    def get_device_health(incident_id: int | None = None) -> list[dict]:
        """Read-only: Poll Cisco DNA Center device health across all managed devices."""
        return tools.get_device_health(incident_id=incident_id)

    @mcp.tool()
    def get_interface_counters(device: str, incident_id: int | None = None) -> dict[str, dict]:
        """Read-only: Fetch parsed interface status, rates, errors and drop counters for a device."""
        return tools.get_interface_counters(device=device, incident_id=incident_id)

    @mcp.tool()
    def get_topology(incident_id: int | None = None) -> dict:
        """Read-only: Fetch physical network topology (nodes and inter-switch links)."""
        return tools.get_topology(incident_id=incident_id)

    @mcp.tool()
    def run_show_command(device: str, command: str, incident_id: int | None = None) -> str:
        """Read-only: Run an allowlisted IOS-XE 'show' command on a device."""
        return tools.run_show_command(device=device, command=command, incident_id=incident_id)

    @mcp.tool()
    def backup_running_config(device: str, incident_id: int | None = None) -> dict:
        """Guardrail write: Copy running-config to device flash and store SHA-256 backup in SQLite."""
        plan(device, incident_id)
        return tools.backup_running_config(device=device, incident_id=incident_id)

    @mcp.tool()
    def apply_playbook(
        device: str,
        playbook_id: str,
        backup_id: int,
        interface: str | None = None,
        incident_id: int | None = None,
        require_approval: bool = False,
    ) -> dict:
        """Guardrail write: Execute an allowlisted remediation playbook (requires backup + approval if high risk)."""
        params = {"interface": interface} if interface else {}
        inc = plan(device, incident_id)
        if (playbook_id != inc["playbook_id"] or params != json.loads(inc["playbook_params"])
                or (require_approval and not db.authorized(inc["id"]))):
            raise GuardrailError("Requested change differs from authorized plan")
        tools._backup(device, backup_id, incident_id)
        result = coordinator.execute_remediation(inc["id"], backup_id=backup_id)
        return {"incident_id": result["id"], "status": result["status"]}

    @mcp.tool()
    def rollback_config(device: str, backup_id: int, incident_id: int | None = None) -> dict:
        """Guardrail write: Restore saved running-config via 'configure replace' and verify SHA-256."""
        inc = plan(device, incident_id, verifying=True)
        if inc["backup_id"] != backup_id or db.clock.now() < inc["verify_due_at"]:
            raise GuardrailError("Rollback requires a due verification and the original backup")
        result = coordinator.verify_if_due(inc["id"])
        return {"incident_id": result["id"], "status": result["status"]}

    return mcp


def main() -> None:  # pragma: no cover
    settings = Settings.from_env()
    db = Database(settings.db_path)
    driver = build_driver(settings)
    db.bind(settings.target_mode, settings.mode, "service")
    server = create_mcp_server(NetworkTools(driver, db), settings)
    try:
        server.run()
    finally:
        driver.close()
        db.close()


if __name__ == "__main__":  # pragma: no cover
    main()
