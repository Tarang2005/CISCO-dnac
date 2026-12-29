"""Allowlisted remediation playbooks.

The LLM never writes CLI commands. It picks a `playbook_id` from `PLAYBOOKS`,
and `render_playbook_commands()` expands fixed command templates with strictly
validated parameters.
"""
from __future__ import annotations

from dataclasses import dataclass

from .models import IssueType, Risk
from .netutil import canonical_iface


class PlaybookError(ValueError):
    pass


@dataclass(frozen=True)
class Playbook:
    id: str
    issue_type: IssueType | None
    target_cause: str
    base_risk: Risk
    requires_interface: bool
    mode: str                         # "exec" | "config" | "none"
    description: str
    template: tuple[str, ...]


PLAYBOOKS: dict[str, Playbook] = {
    "PB_DISABLE_DEBUG": Playbook(
        id="PB_DISABLE_DEBUG",
        issue_type=IssueType.HIGH_CPU,
        target_cause="DEBUG_ENABLED",
        base_risk=Risk.LOW,
        requires_interface=False,
        mode="exec",
        description="Turn off active packet debugging ('undebug all') causing CPU hog.",
        template=("undebug all",),
    ),
    "PB_APPLY_COPP": Playbook(
        id="PB_APPLY_COPP",
        issue_type=IssueType.HIGH_CPU,
        target_cause="CONTROL_PLANE_FLOOD",
        base_risk=Risk.HIGH,
        requires_interface=False,
        mode="config",
        description="Attach control-plane policing policy INTELLINET-COPP to rate-limit punted flood traffic.",
        template=("control-plane", "service-policy input INTELLINET-COPP", "end"),
    ),
    "PB_INTF_NO_SHUT": Playbook(
        id="PB_INTF_NO_SHUT",
        issue_type=IssueType.INTERFACE_FAILURE,
        target_cause="ADMIN_SHUTDOWN",
        base_risk=Risk.LOW,
        requires_interface=True,
        mode="config",
        description="Re-enable an administratively shut down interface ('no shutdown').",
        template=("interface {interface}", "no shutdown", "end"),
    ),
    "PB_INTF_ERRDISABLE_RECOVER": Playbook(
        id="PB_INTF_ERRDISABLE_RECOVER",
        issue_type=IssueType.INTERFACE_FAILURE,
        target_cause="ERR_DISABLED",
        base_risk=Risk.HIGH,
        requires_interface=True,
        mode="config",
        description="Bounce an err-disabled interface ('shutdown' then 'no shutdown') after verifying cause.",
        template=("interface {interface}", "shutdown", "no shutdown", "end"),
    ),
    "PB_INTF_AUTONEG": Playbook(
        id="PB_INTF_AUTONEG",
        issue_type=IssueType.PACKET_LOSS,
        target_cause="DUPLEX_MISMATCH",
        base_risk=Risk.LOW,
        requires_interface=True,
        mode="config",
        description="Restore auto-negotiation ('duplex auto', 'speed auto') to clear duplex mismatch errors.",
        template=("interface {interface}", "duplex auto", "speed auto", "end"),
    ),
    "PB_APPLY_QOS_SHAPE": Playbook(
        id="PB_APPLY_QOS_SHAPE",
        issue_type=IssueType.CONGESTION,
        target_cause="BULK_TRAFFIC_UNSHAPED",
        base_risk=Risk.LOW,
        requires_interface=True,
        mode="config",
        description="Attach egress QoS policy INTELLINET-SHAPE-BULK to police bulk (DSCP CS1) traffic.",
        template=("interface {interface}", "service-policy output INTELLINET-SHAPE-BULK", "end"),
    ),
    "PB_RESTORE_SPEED_AUTO": Playbook(
        id="PB_RESTORE_SPEED_AUTO",
        issue_type=IssueType.CONGESTION,
        target_cause="SPEED_MISCONFIG",
        base_risk=Risk.HIGH,
        requires_interface=True,
        mode="config",
        description="Remove throttled static port speed by restoring 'speed auto' and 'duplex auto'.",
        template=("interface {interface}", "speed auto", "duplex auto", "end"),
    ),
    "PB_ESCALATE_ONLY": Playbook(
        id="PB_ESCALATE_ONLY",
        issue_type=None,
        target_cause="UNFIXABLE_OR_PHYSICAL",
        base_risk=Risk.LOW,
        requires_interface=False,
        mode="none",
        description="Do not touch the device; escalate immediately to a human operator with evidence.",
        template=(),
    ),
}

CAUSE_TO_PLAYBOOK: dict[str, str] = {
    "DEBUG_ENABLED": "PB_DISABLE_DEBUG",
    "CONTROL_PLANE_FLOOD": "PB_APPLY_COPP",
    "RUNAWAY_PROCESS": "PB_ESCALATE_ONLY",
    "ADMIN_SHUTDOWN": "PB_INTF_NO_SHUT",
    "ERR_DISABLED": "PB_INTF_ERRDISABLE_RECOVER",
    "PHYSICAL_LINK_DOWN": "PB_ESCALATE_ONLY",
    "DUPLEX_MISMATCH": "PB_INTF_AUTONEG",
    "PHYSICAL_MEDIA_ERRORS": "PB_ESCALATE_ONLY",
    "BULK_TRAFFIC_UNSHAPED": "PB_APPLY_QOS_SHAPE",
    "SPEED_MISCONFIG": "PB_RESTORE_SPEED_AUTO",
    "UNKNOWN": "PB_ESCALATE_ONLY",
}


def playbooks_for(issue_type: str) -> list[Playbook]:
    return [
        p for p in PLAYBOOKS.values()
        if p.issue_type is None or p.issue_type.value == issue_type
    ]


def render_playbook_commands(playbook_id: str, params: dict | None = None) -> tuple[Playbook, list[str]]:
    pb = PLAYBOOKS.get(playbook_id)
    if pb is None:
        raise PlaybookError(f"Playbook '{playbook_id}' is not in the allowlist")
    if params is None:
        params = {}
    if not isinstance(params, dict) or set(params) != ({"interface"} if pb.requires_interface else set()):
        raise PlaybookError("Invalid playbook parameters")
    clean: dict[str, str] = {}
    if pb.requires_interface:
        iface = canonical_iface(params.get("interface", ""))
        if not iface:
            raise PlaybookError(f"Playbook '{playbook_id}' requires a valid interface name")
        clean["interface"] = iface
    commands = [line.format(**clean) for line in pb.template]
    return pb, commands
