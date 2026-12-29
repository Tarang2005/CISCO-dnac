"""Root-cause catalogue shared by the simulator, diagnosis and playbooks.

The LLM may only answer with one of these categories (or UNKNOWN), and may
only pick a playbook registered for that category.
"""
from __future__ import annotations

ROOT_CAUSES: dict[str, dict[str, str]] = {
    "HIGH_CPU": {
        "DEBUG_ENABLED": "A debug (e.g. 'debug ip packet detail') was left on and floods the Logger / IP Input processes.",
        "CONTROL_PLANE_FLOOD": "Excess traffic (e.g. ARP storm) is punted to the CPU; ARP Input dominates and no CoPP policy is attached.",
        "RUNAWAY_PROCESS": "A single IOS process (e.g. SNMP ENGINE) is consuming CPU with no debug or punt flood; needs a human.",
    },
    "INTERFACE_FAILURE": {
        "ADMIN_SHUTDOWN": "The interface was administratively shut down ('shutdown' in config).",
        "ERR_DISABLED": "The port was err-disabled (e.g. BPDU Guard, link-flap).",
        "PHYSICAL_LINK_DOWN": "Admin up but no carrier (notconnect): cable unplugged or peer down; needs a human.",
    },
    "PACKET_LOSS": {
        "DUPLEX_MISMATCH": "Port hard-set to half duplex while the peer runs full: late collisions, runts, CDP duplex-mismatch log.",
        "PHYSICAL_MEDIA_ERRORS": "CRC/input errors on a full-duplex link: bad cable or optic; needs a human.",
    },
    "CONGESTION": {
        "BULK_TRAFFIC_UNSHAPED": "Bulk (CS1) traffic exceeds link capacity and no shaping policy is attached: output drops at high utilisation.",
        "SPEED_MISCONFIG": "Port hard-set to a lower speed (e.g. 'speed 100') so normal load saturates it.",
    },
}

UNKNOWN = "UNKNOWN"


def causes_for(issue_type: str) -> list[str]:
    return list(ROOT_CAUSES.get(issue_type, {}).keys())


def all_causes() -> list[str]:
    return [c for group in ROOT_CAUSES.values() for c in group] + [UNKNOWN]
