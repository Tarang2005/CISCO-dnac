"""Shared enums and small data types used across the pipeline."""
from __future__ import annotations

from enum import Enum


class IssueType(str, Enum):
    HIGH_CPU = "HIGH_CPU"
    PACKET_LOSS = "PACKET_LOSS"
    INTERFACE_FAILURE = "INTERFACE_FAILURE"
    CONGESTION = "CONGESTION"


class Status(str, Enum):
    OPEN = "OPEN"                            # detected, not yet diagnosed
    DIAGNOSED = "DIAGNOSED"                  # LLM picked a playbook
    AWAITING_APPROVAL = "AWAITING_APPROVAL"  # high risk, waiting on operator
    REMEDIATING = "REMEDIATING"              # backup taken, playbook running
    VERIFYING = "VERIFYING"                  # waiting for fresh telemetry
    RESOLVED = "RESOLVED"                    # verifier passed
    ROLLED_BACK = "ROLLED_BACK"              # verifier failed, config restored
    ESCALATED = "ESCALATED"                  # handed to a human
    ALERTED = "ALERTED"                      # baseline mode: alert only

    @property
    def is_terminal(self) -> bool:
        return self in (Status.RESOLVED, Status.ESCALATED)


class Risk(str, Enum):
    LOW = "LOW"
    HIGH = "HIGH"


ACTIVE_STATUSES = (
    Status.OPEN.value,
    Status.DIAGNOSED.value,
    Status.AWAITING_APPROVAL.value,
    Status.REMEDIATING.value,
    Status.VERIFYING.value,
    Status.ROLLED_BACK.value,
    Status.ALERTED.value,
)
