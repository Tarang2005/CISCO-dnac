"""LLM Diagnosis & Allowlisted Playbook Selection (with deterministic fallback).

Rules enforced (Agent.md + Slide 8):
  - The LLM NEVER writes CLI commands.
  - `playbook_id` is constrained to the allowlisted `PLAYBOOKS` registry for the
    incident's `issue_type` (both in the JSON Schema enum sent to the local LLM
    and in Pydantic post-validation).
  - If confidence is below `llm_min_confidence`, remediation is suppressed in
    favour of `PB_ESCALATE_ONLY`.
  - Defaults to a local OpenAI-compatible server (Ollama / LM Studio) and falls
    back cleanly to deterministic evidence rules when no LLM server is running.
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable, cast

from pydantic import BaseModel, Field, ValidationError, field_validator

from .causes import ROOT_CAUSES, UNKNOWN, causes_for
from .config import Settings
from .db import Database
from .evidence import EvidenceBundle
from .llm_adapter import adapt_team_result, parse_result, validate_fields
from .validation import valid_device
from .models import IssueType, Status
from .netutil import canonical_iface
from .parsers import parse_show_processes_cpu
from .playbooks import CAUSE_TO_PLAYBOOK, PLAYBOOKS, playbooks_for


class DiagnosisOutput(BaseModel):
    root_cause_category: str
    root_cause_summary: str = Field(min_length=5, max_length=600)
    evidence_cited: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    playbook_id: str
    target_interface: str | None = None

    @field_validator("playbook_id")
    @classmethod
    def _playbook_must_be_allowlisted(cls, v: str) -> str:
        if v not in PLAYBOOKS:
            raise ValueError(f"Playbook '{v}' is not in the allowlist")
        return v


def build_json_schema(issue_type: str) -> dict:
    valid_causes = causes_for(issue_type) + [UNKNOWN]
    valid_playbooks = [p.id for p in playbooks_for(issue_type)]
    return {
        "name": "intellinet_diagnosis",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "root_cause_category": {"type": "string", "enum": valid_causes},
                "root_cause_summary": {"type": "string"},
                "evidence_cited": {"type": "array", "items": {"type": "string"}},
                "confidence": {"type": "number"},
                "playbook_id": {"type": "string", "enum": valid_playbooks},
                "target_interface": {"type": ["string", "null"]},
            },
            "required": [
                "root_cause_category",
                "root_cause_summary",
                "evidence_cited",
                "confidence",
                "playbook_id",
                "target_interface",
            ],
            "additionalProperties": False,
        },
    }


def build_llm_prompt(bundle: EvidenceBundle) -> tuple[str, str]:
    valid_causes = ROOT_CAUSES.get(bundle.issue_type, {})
    pbs = playbooks_for(bundle.issue_type)
    cause_lines = "\n".join(f"  - {k}: {desc}" for k, desc in valid_causes.items())
    pb_lines = "\n".join(
        f"  - {p.id} (for {p.target_cause}, risk={p.base_risk.value}): {p.description}"
        for p in pbs
    )
    system = (
        "You are Intelli-Net, an enterprise Cisco IOS-XE root-cause diagnosis engine. "
        "Analyze ONLY the supplied telemetry, interface counters, topology and CLI outputs. "
        "NEVER invent or output raw CLI commands. Pick ONLY one allowlisted playbook_id "
        "matching the diagnosed root_cause_category, or PB_ESCALATE_ONLY if unfixable. "
        "Return strictly valid JSON matching the requested schema."
    )
    cli_blocks = "\n\n".join(f"--- {cmd} ---\n{out}" for cmd, out in bundle.cli.items())
    user = (
        f"INCIDENT #{bundle.incident_id}\n"
        f"Device: {bundle.device} (role={bundle.device_role})\n"
        f"Issue Type: {bundle.issue_type}\n"
        f"Affected Interface: {bundle.interface or 'N/A'}\n"
        f"Topology Neighbor: {json.dumps(bundle.neighbor)}\n\n"
        f"Allowed root_cause_category values:\n{cause_lines}\n  - UNKNOWN: Insufficient or ambiguous evidence\n\n"
        f"Allowed playbook_id values:\n{pb_lines}\n\n"
        f"Interface Counters:\n{json.dumps(bundle.counters, indent=2)}\n\n"
        f"CLI Evidence:\n{cli_blocks}"
    )
    return system, user


def diagnose_with_rules(bundle: EvidenceBundle) -> DiagnosisOutput:
    """Deterministic IOS-XE diagnostic rules grounded in CLI & counter evidence."""
    issue = bundle.issue_type
    iface = bundle.interface
    cli = bundle.cli
    log_txt = cli.get("show logging", "")
    cited: list[str] = []

    if issue == IssueType.HIGH_CPU.value:
        dbg = cli.get("show debugging", "").strip()
        cpu_parsed = parse_show_processes_cpu(cli.get("show processes cpu sorted", ""))
        top = {p["process"]: p["five_sec"] for p in cpu_parsed["top_processes"]}

        if dbg and "debugging is on" in dbg.lower():
            cited.append(f"show debugging: {dbg.splitlines()[-1].strip()}")
            if "Logger" in top:
                cited.append(f"show processes cpu sorted: Logger at {top['Logger']}%")
            return DiagnosisOutput(
                root_cause_category="DEBUG_ENABLED",
                root_cause_summary=(
                    f"Active packet debugging on {bundle.device} is flooding the Logger/IP Input "
                    f"processes ({cpu_parsed['five_sec']}% total CPU)."
                ),
                evidence_cited=cited,
                confidence=0.96,
                playbook_id="PB_DISABLE_DEBUG",
                target_interface=None,
            )

        if top.get("ARP Input", 0.0) >= 20.0 or "punted to cpu" in log_txt.lower():
            if "ARP Input" in top:
                cited.append(f"show processes cpu sorted: ARP Input at {top['ARP Input']}%")
            for line in log_txt.splitlines():
                if "HIGH_RATE" in line or "MACFLAP" in line:
                    cited.append(line.strip())
            return DiagnosisOutput(
                root_cause_category="CONTROL_PLANE_FLOOD",
                root_cause_summary=(
                    f"High rate of punted ARP traffic is saturating {bundle.device} control plane "
                    f"with no input CoPP service-policy attached."
                ),
                evidence_cited=cited,
                confidence=0.93,
                playbook_id="PB_APPLY_COPP",
                target_interface=None,
            )

        hog = cpu_parsed["top_processes"][0] if cpu_parsed["top_processes"] else {"process": "unknown", "five_sec": 0}
        cited.append(f"Top CPU process: {hog['process']} at {hog['five_sec']}%")
        return DiagnosisOutput(
            root_cause_category="RUNAWAY_PROCESS",
            root_cause_summary=(
                f"Process '{hog['process']}' is consuming {hog['five_sec']}% CPU without active debugs "
                f"or control-plane punt flood; requires operator investigation."
            ),
            evidence_cited=cited,
            confidence=0.90,
            playbook_id="PB_ESCALATE_ONLY",
            target_interface=None,
        )

    if issue == IssueType.INTERFACE_FAILURE.value and iface:
        show_if = cli.get(f"show interfaces {iface}", "")
        err_dis = cli.get("show interfaces status err-disabled", "")
        run_if = cli.get(f"show running-config interface {iface}", "")

        err_rows = [ln.strip() for ln in err_dis.splitlines()[1:] if ln.strip()]
        if "(err-disabled)" in show_if.lower() or bool(err_rows):
            for line in err_rows:
                cited.append(f"err-disabled: {line}")
            for line in log_txt.splitlines():
                if "ERR_DISABLE" in line or "BPDUGUARD" in line:
                    cited.append(line.strip())
            return DiagnosisOutput(
                root_cause_category="ERR_DISABLED",
                root_cause_summary=f"Interface {iface} on {bundle.device} entered err-disabled state (BPDU Guard).",
                evidence_cited=cited,
                confidence=0.94,
                playbook_id="PB_INTF_ERRDISABLE_RECOVER",
                target_interface=iface,
            )

        if "administratively down" in show_if.lower() or re.search(r"^\s*shutdown\s*$", run_if, re.M):
            cited.append(f"{iface} is administratively down ('shutdown' present in interface config)")
            return DiagnosisOutput(
                root_cause_category="ADMIN_SHUTDOWN",
                root_cause_summary=f"Interface {iface} on {bundle.device} is administratively shut down.",
                evidence_cited=cited,
                confidence=0.97,
                playbook_id="PB_INTF_NO_SHUT",
                target_interface=iface,
            )

        cited.append(f"{iface} admin UP, oper down (notconnect)")
        return DiagnosisOutput(
            root_cause_category="PHYSICAL_LINK_DOWN",
            root_cause_summary=(
                f"Interface {iface} on {bundle.device} is enabled in config but has no physical carrier "
                f"(unplugged cable, failed SFP, or powered-off peer)."
            ),
            evidence_cited=cited,
            confidence=0.92,
            playbook_id="PB_ESCALATE_ONLY",
            target_interface=iface,
        )

    if issue == IssueType.PACKET_LOSS.value and iface:
        show_if = cli.get(f"show interfaces {iface}", "")
        run_if = cli.get(f"show running-config interface {iface}", "")
        ic = bundle.counters.get(iface, {})

        is_half = (
            "half-duplex" in show_if.lower()
            or re.search(r"^\s*duplex half\s*$", run_if, re.M) is not None
            or ic.get("late_collisions", 0) > 0
            or "DUPLEX_MISMATCH" in log_txt
        )
        if is_half:
            cited.append(f"{iface} running Half-duplex with late_collisions={ic.get('late_collisions', 0)}")
            for line in log_txt.splitlines():
                if "DUPLEX_MISMATCH" in line:
                    cited.append(line.strip())
            return DiagnosisOutput(
                root_cause_category="DUPLEX_MISMATCH",
                root_cause_summary=(
                    f"Interface {iface} on {bundle.device} is locked to half-duplex while its peer runs "
                    f"full-duplex, causing late collisions, runts and packet loss."
                ),
                evidence_cited=cited,
                confidence=0.96,
                playbook_id="PB_INTF_AUTONEG",
                target_interface=iface,
            )

        cited.append(f"{iface} Full-duplex with CRC={ic.get('crc', 0)}, in_errors={ic.get('in_errors', 0)}")
        return DiagnosisOutput(
            root_cause_category="PHYSICAL_MEDIA_ERRORS",
            root_cause_summary=(
                f"Interface {iface} on {bundle.device} is accumulating CRC/FCS input errors at full-duplex, "
                f"indicating faulty cabling or transceiver hardware."
            ),
            evidence_cited=cited,
            confidence=0.91,
            playbook_id="PB_ESCALATE_ONLY",
            target_interface=iface,
        )

    if issue == IssueType.CONGESTION.value and iface:
        run_if = cli.get(f"show running-config interface {iface}", "")
        pol_if = cli.get(f"show policy-map interface {iface}", "").strip()
        ic = bundle.counters.get(iface, {})

        m_spd = re.search(r"^\s*speed (10|100)\s*$", run_if, re.M)
        if m_spd:
            cited.append(f"running-config interface {iface}: 'speed {m_spd.group(1)}' throttling link capacity")
            cited.append(f"util_pct={ic.get('util_pct')}%, out_drops={ic.get('out_drops')}")
            return DiagnosisOutput(
                root_cause_category="SPEED_MISCONFIG",
                root_cause_summary=(
                    f"Interface {iface} on {bundle.device} is statically throttled to {m_spd.group(1)} Mb/s, "
                    f"causing normal link load to saturate the port and drop packets."
                ),
                evidence_cited=cited,
                confidence=0.95,
                playbook_id="PB_RESTORE_SPEED_AUTO",
                target_interface=iface,
            )

        if not pol_if and "service-policy output" not in run_if:
            cited.append(f"{iface} util_pct={ic.get('util_pct')}%, out_drops={ic.get('out_drops')}, no egress QoS policy")
            return DiagnosisOutput(
                root_cause_category="BULK_TRAFFIC_UNSHAPED",
                root_cause_summary=(
                    f"Unshaped bulk traffic on {bundle.device} {iface} is exhausting egress bandwidth and "
                    f"causing output queue drops."
                ),
                evidence_cited=cited,
                confidence=0.92,
                playbook_id="PB_APPLY_QOS_SHAPE",
                target_interface=iface,
            )

    return DiagnosisOutput(
        root_cause_category=UNKNOWN,
        root_cause_summary=f"Ambiguous or unresolved symptoms on {bundle.device}; escalating to operator.",
        evidence_cited=cited,
        confidence=0.4,
        playbook_id=CAUSE_TO_PLAYBOOK[UNKNOWN],
        target_interface=iface,
    )


class Diagnoser:
    """Runs local LLM diagnosis (Ollama / OpenAI-compatible) with strict schema
    validation and automatic fallback to deterministic rules."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        chat_fn: Callable[[str, str, dict], str] | None = None,
    ):
        self.team_module: Callable[[dict], str] | None = None
        self.settings = settings
        self.db = db
        self._chat_fn = chat_fn

    def diagnose(self, incident: dict, bundle: EvidenceBundle) -> DiagnosisOutput:
        iid = int(incident["id"])
        issue_type = incident["issue_type"]
        if (not valid_device(bundle.device) or bundle.device != incident["device"]
                or bundle.incident_id != iid or bundle.issue_type != issue_type
                or bundle.interface != incident.get("interface")):
            raise ValueError("Evidence and incident target mismatch")
        provider = self.settings.llm_provider.lower()
        source = "rules"

        if provider == "rules":
            result = diagnose_with_rules(bundle)
        else:
            try:
                raw_json = self._call_llm(bundle)
                result = self._validate_llm_output(raw_json, issue_type, bundle.interface)
                source = "llm"
            except Exception as e:
                self.db.audit(
                    "diagnose", "LLM", "llm_fallback_to_rules", incident_id=iid, ok=False,
                    detail={"error": type(e).__name__},
                )
                result = diagnose_with_rules(bundle)
                source = "llm->rules"

        # Low-confidence guardrail: never execute changes on a weak guess
        if result.confidence < self.settings.llm_min_confidence and result.playbook_id != "PB_ESCALATE_ONLY":
            self.db.audit(
                "diagnose", "ENGINE", "low_confidence_escalate_override", incident_id=iid,
                detail={"confidence": result.confidence, "min": self.settings.llm_min_confidence,
                        "original_playbook": result.playbook_id},
            )
            result = result.model_copy(update={"playbook_id": "PB_ESCALATE_ONLY"})

        pb = PLAYBOOKS[result.playbook_id]
        params: dict[str, Any] = {}
        if pb.requires_interface:
            iface = canonical_iface(result.target_interface or bundle.interface or "")
            if not iface:
                result = result.model_copy(update={"playbook_id": "PB_ESCALATE_ONLY"})
            else:
                params["interface"] = iface
                result = result.model_copy(update={"target_interface": iface})

        now = self.db.clock.now()
        self.db.update_incident(
            iid,
            status=Status.DIAGNOSED.value,
            diagnosed_at=now,
            root_cause_category=result.root_cause_category,
            root_cause=result.root_cause_summary,
            diagnosis=result.model_dump(),
            diagnosis_source=source,
            confidence=result.confidence,
            playbook_id=result.playbook_id,
            playbook_params=params,
        )
        self.db.audit(
            "diagnose", "LLM" if source == "llm" else "ENGINE", "incident_diagnosed",
            incident_id=iid,
            detail={"source": source, "cause": result.root_cause_category,
                    "playbook_id": result.playbook_id, "confidence": result.confidence},
        )
        return result

    def _call_llm(self, bundle: EvidenceBundle) -> str:
        if self.team_module is not None:
            return adapt_team_result(self.team_module, bundle, set(self.settings.write_allowlist))
        system, user = build_llm_prompt(bundle)
        schema = build_json_schema(bundle.issue_type)
        if self._chat_fn is not None:
            return self._chat_fn(system, user, schema)

        from openai import BadRequestError, OpenAI
        from openai.types.chat import ChatCompletionMessageParam
        from openai.types.shared_params import ResponseFormatJSONSchema

        client = OpenAI(
            base_url=self.settings.llm_base_url,
            api_key=self.settings.llm_api_key or "ollama",
            timeout=self.settings.llm_timeout_s,
            max_retries=self.settings.retries,
        )
        messages: list[ChatCompletionMessageParam] = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        try:
            resp = client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages,
                temperature=0.0,
                response_format=cast(ResponseFormatJSONSchema, {"type": "json_schema", "json_schema": schema}),
            )
        except BadRequestError:
            # Older Ollama / OpenAI-compatible servers support json_object mode
            resp = client.chat.completions.create(
                model=self.settings.llm_model,
                messages=messages,
                temperature=0.0,
                response_format={"type": "json_object"},
            )
        finally:
            client.close()
        return (resp.choices[0].message.content or "").strip()

    @staticmethod
    def _validate_llm_output(raw_text: str, issue_type: str, default_iface: str | None) -> DiagnosisOutput:
        data = parse_result(raw_text)
        validate_fields(data, set(build_json_schema(issue_type)["schema"]["required"]), default_iface)
        out = DiagnosisOutput.model_validate(data)
        allowed_causes = set(causes_for(issue_type) + [UNKNOWN])
        if out.root_cause_category not in allowed_causes:
            raise ValidationError.from_exception_data(
                "DiagnosisOutput",
                [{"type": "value_error", "loc": ("root_cause_category",),
                  "input": out.root_cause_category, "ctx": {"error": ValueError("invalid cause")}}],
            )
        allowed_pbs = {p.id for p in playbooks_for(issue_type)}
        if out.playbook_id not in allowed_pbs:
            raise ValueError(f"Playbook '{out.playbook_id}' is not valid for issue type {issue_type}")
        if PLAYBOOKS[out.playbook_id].requires_interface:
            iface = canonical_iface(out.target_interface or default_iface or "")
            if not iface:
                raise ValueError(f"Playbook '{out.playbook_id}' requires a valid target_interface")
            out = out.model_copy(update={"target_interface": iface})
        return out
