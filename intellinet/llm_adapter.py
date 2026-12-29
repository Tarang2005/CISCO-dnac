"""Security boundary for an optional team-supplied diagnosis function."""
from __future__ import annotations

import json
import re
from dataclasses import asdict
from typing import Callable

from .evidence import EvidenceBundle
from .netutil import canonical_iface
from .playbooks import CAUSE_TO_PLAYBOOK
from .validation import redact, valid_device

_CLI = re.compile(
    r"(?i)(?:[\r\n;|<>$\x60]|\b(?:reload|configure|conf t|erase|write memory|shutdown|"
    r"copy running-config|undebug|debug ip|no shut|service-policy|show|interface\s+[A-Za-z]+\s*\d+|"
    r"speed (?:auto|\d+)|duplex (?:auto|half|full)|control-plane|enable secret|write erase)\b)"
)


def _unique(pairs: list[tuple]) -> dict:
    result: dict = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate field")
        result[key] = value
    return result


def parse_result(raw: str) -> dict:
    if not isinstance(raw, str) or len(raw) > 16384:
        raise ValueError("Expected bounded JSON")
    data = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(data, dict):
        raise ValueError("Expected object")
    return data


def validate_fields(data: dict, expected: set[str], interface: str | None) -> None:
    if set(data) != expected or type(data["confidence"]) not in (int, float):
        raise ValueError("Invalid schema")
    if data["playbook_id"] not in ("PB_ESCALATE_ONLY", CAUSE_TO_PLAYBOOK.get(data["root_cause_category"])):
        raise ValueError("Cause and playbook disagree")
    target = data["target_interface"]
    if target is not None and (not canonical_iface(target) or canonical_iface(target) != interface):
        raise ValueError("Unexpected interface")
    citations = data["evidence_cited"]
    if not isinstance(citations, list) or len(citations) > 20:
        raise ValueError("Invalid citations")
    for text in [data["root_cause_summary"], *citations]:
        if not isinstance(text, str) or not text.strip() or len(text) > 600 or _CLI.search(text) or redact(text) != text:
            raise ValueError("Unsafe diagnosis text")


# TODO LLM_TEAM_INTEGRATION_POINT: supply a JSON-returning function, never a driver.
def adapt_team_result(module: Callable[[dict], str], bundle: EvidenceBundle, devices: set[str]) -> str:
    if not valid_device(bundle.device) or bundle.device not in devices:
        raise ValueError("Unsupported device")
    payload = asdict(bundle)
    payload["evidence_ids"] = ["counters", "topology", *[f"cli-{i}" for i in range(len(bundle.cli))]]
    result = parse_result(module(payload))
    if set(result) != {"root_cause_category", "confidence", "explanation", "playbook_id",
                       "evidence_references", "escalation_recommended"}:
        raise ValueError("Unexpected team response")
    refs = result.pop("evidence_references")
    escalate = result.pop("escalation_recommended")
    if (not isinstance(refs, list) or not refs or not set(refs).issubset(payload["evidence_ids"])
            or not isinstance(escalate, bool)):
        raise ValueError("Invalid evidence or recommendation")
    result.update(root_cause_summary=result.pop("explanation"), evidence_cited=refs,
                  target_interface=bundle.interface)
    # Validate before honoring escalation so it cannot mask an invalid ID.
    from .diagnosis import Diagnoser
    parsed = Diagnoser._validate_llm_output(json.dumps(result), bundle.issue_type, bundle.interface)
    if escalate:
        parsed = parsed.model_copy(update={"playbook_id": "PB_ESCALATE_ONLY"})
    return parsed.model_dump_json()
