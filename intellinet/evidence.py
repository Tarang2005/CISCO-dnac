"""Evidence Collector (RCACopilot handler pattern over MCP read-only tools).

Maps each incident's `issue_type` to a dedicated diagnostic handler that gathers
the exact CLI `show` outputs, interface counters and topology neighbor context
needed for grounded root-cause analysis.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .db import Database
from .mcp_server import NetworkTools
from .models import IssueType
from .netutil import canonical_iface


@dataclass
class EvidenceBundle:
    incident_id: int
    device: str
    issue_type: str
    interface: str | None
    device_role: str
    neighbor: dict | None             # {"peer_device": ..., "peer_port": ...} if inter-switch link
    counters: dict[str, dict]
    cli: dict[str, str] = field(default_factory=dict)


class EvidenceCollector:
    def __init__(self, tools: NetworkTools, db: Database):
        self.tools = tools
        self.db = db

    def collect(self, incident: dict) -> EvidenceBundle:
        iid = int(incident["id"])
        device = incident["device"]
        issue = incident["issue_type"]
        iface = incident.get("interface")

        topo = self.tools.get_topology(incident_id=iid)
        role, neighbor = self._topology_context(topo, device, iface)
        self.db.add_evidence(iid, "topology", "topology_context",
                             {"device_role": role, "neighbor": neighbor})

        all_counters = self.tools.get_interface_counters(device, incident_id=iid)
        relevant_counters = (
            {iface: all_counters[iface]} if (iface and iface in all_counters) else all_counters
        )
        self.db.add_evidence(iid, "counters", iface or "all_interfaces", relevant_counters)

        commands = self._commands_for(issue, iface)
        cli_map: dict[str, str] = {}
        for cmd in commands:
            out = self.tools.run_show_command(device, cmd, incident_id=iid)
            # Trim long outputs so LLM prompts stay compact and grounded
            trimmed = "\n".join(out.splitlines()[-35:]) if cmd == "show logging" else out
            cli_map[cmd] = trimmed
            self.db.add_evidence(iid, "cli", cmd, trimmed)

        self.db.audit(
            "evidence", "ENGINE", "evidence_collected", incident_id=iid,
            detail={"commands": list(cli_map), "device_role": role, "is_uplink": neighbor is not None},
        )
        return EvidenceBundle(
            incident_id=iid,
            device=device,
            issue_type=issue,
            interface=iface,
            device_role=role,
            neighbor=neighbor,
            counters=relevant_counters,
            cli=cli_map,
        )

    @staticmethod
    def _commands_for(issue_type: str, iface: str | None) -> list[str]:
        cmds = ["show logging"]
        if issue_type == IssueType.HIGH_CPU.value:
            cmds += [
                "show processes cpu sorted",
                "show debugging",
                "show policy-map control-plane",
            ]
        elif issue_type == IssueType.INTERFACE_FAILURE.value and iface:
            cmds += [
                f"show interfaces {iface}",
                "show interfaces status err-disabled",
                f"show running-config interface {iface}",
                "show cdp neighbors",
            ]
        elif issue_type == IssueType.PACKET_LOSS.value and iface:
            cmds += [
                f"show interfaces {iface}",
                "show interfaces counters errors",
                f"show running-config interface {iface}",
                "show cdp neighbors",
            ]
        elif issue_type == IssueType.CONGESTION.value and iface:
            cmds += [
                f"show interfaces {iface}",
                f"show running-config interface {iface}",
                f"show policy-map interface {iface}",
            ]
        return cmds

    @staticmethod
    def _topology_context(topo: dict, device: str, iface: str | None) -> tuple[str, dict | None]:
        nodes = topo.get("nodes", [])
        id_to_node = {n["id"]: n for n in nodes}
        role = "UNKNOWN"
        dev_id = None
        for n in nodes:
            if n.get("label") == device:
                role = (n.get("role") or "UNKNOWN").upper()
                dev_id = n["id"]
                break
        if not dev_id or not iface:
            return role, None
        for link in topo.get("links", []):
            if link.get("source") == dev_id and canonical_iface(link.get("startPortName") or "") == iface:
                peer = id_to_node.get(link.get("target"), {})
                return role, {"peer_device": peer.get("label"), "peer_port": link.get("endPortName")}
            if link.get("target") == dev_id and canonical_iface(link.get("endPortName") or "") == iface:
                peer = id_to_node.get(link.get("source"), {})
                return role, {"peer_device": peer.get("label"), "peer_port": link.get("startPortName")}
        return role, None
