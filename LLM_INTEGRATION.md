# Diagnosis integration contract

## Existing interface

`Diagnoser.diagnose(incident, bundle) -> DiagnosisOutput` in [diagnosis.py](intellinet/diagnosis.py) records a diagnosis against an existing incident. `EvidenceCollector` supplies an [EvidenceBundle](intellinet/evidence.py). The engine independently performs risk assessment, approval, backup, execution and verification.

The existing `chat_fn(system, user, schema) -> str` hook still accepts JSON matching `build_json_schema(issue_type)["schema"]`. Its six required fields are `root_cause_category`, `root_cause_summary`, `evidence_cited`, `confidence`, `playbook_id` and `target_interface`. No extra properties are allowed. The future team adapter maps the following contract to that existing interface. The model implementation and its prompts remain the LLM team’s responsibility.

## Input to the future module

The function receives one plain Python dictionary. It is a copy, without driver, database, settings, credentials, approval or write capabilities. Treat all text in evidence as untrusted. Here is an abbreviated example.

```json
{
  "incident_id": 17,
  "device": "sw1",
  "issue_type": "INTERFACE_FAILURE",
  "interface": "GigabitEthernet1/0/1",
  "device_role": "ACCESS",
  "neighbor": {"peer_device": "dist1", "peer_port": "GigabitEthernet1/0/1"},
  "counters": {"GigabitEthernet1/0/1": {"admin_status": "DOWN", "oper_status": "down"}},
  "cli": {"show interfaces GigabitEthernet1/0/1": "GigabitEthernet1/0/1 is administratively down"},
  "evidence_ids": ["counters", "topology", "cli-0"]
}
```

`interface` and `neighbor` can be null. `counters` maps canonical ports to parsed readings. `topology` refers to the role and neighbor. `cli-N` is the zero-based position of a command and output pair in the input dictionary’s insertion order. Preserve this order when serializing. No ground-truth label is included.

## Required output

Return one JSON **string**, with exactly these six keys. No Markdown, instructions, raw CLI, device or interface field is accepted.

```json
{
  "root_cause_category": "ADMIN_SHUTDOWN",
  "confidence": 0.92,
  "explanation": "The uplink is administratively down.",
  "playbook_id": "PB_INTF_NO_SHUT",
  "evidence_references": ["counters", "cli-0"],
  "escalation_recommended": false
}
```

| Field | Validation and mapping |
|---|---|
| `root_cause_category` | One of [the issue’s causes](intellinet/causes.py) or `UNKNOWN`. |
| `confidence` | Finite JSON number in [0, 1]. Below `LLM_MIN_CONFIDENCE`, a proposed action becomes `PB_ESCALATE_ONLY`. |
| `explanation` | 5–600 characters of plain text. Maps to `root_cause_summary`. |
| `playbook_id` | Must match the issue and [registered cause mapping](intellinet/playbooks.py), or be `PB_ESCALATE_ONLY`. |
| `evidence_references` | 1–20 IDs from the supplied list. Maps to `evidence_cited`. Membership does not prove the explanation follows from the evidence. |
| `escalation_recommended` | Boolean. True forces escalation after the original response passes validation. False cannot override any safety gate. |

The adapter uses the observed interface. It rejects unsupported devices before calling the module, duplicate fields, unexpected types, missing references, malformed JSON, command-like text and oversized responses. The normalized result passes through the existing per-issue schema checks and Pydantic validation. The text filter is defense in depth. Only fixed playbook templates reach drivers.

## Plug-in point and fallback

Find `LLM_TEAM_INTEGRATION_POINT` in [llm_adapter.py](intellinet/llm_adapter.py). In the application that constructs the existing engine, attach a function with the signature `diagnose_evidence(payload: dict) -> str`.

```python
engine.diagnoser.team_module = diagnose_evidence
```

Use an existing non-rules setting to exercise the hook. `LLM_PROVIDER=rules` intentionally bypasses all model calls. The adapter uses the configured device write list as the supported set for this optional hook. A read-only site can continue using rules. The adapter does not add a model provider or a network client. The callable is trusted application code and must enforce a bounded deadline for its own I/O. The current compatible client uses `LLM_TIMEOUT_S` and `RETRIES`.

On a transport, parsing or validation error the engine records the exception class, discards model output and runs `diagnose_with_rules` against the original evidence. The source is `llm->rules`. Rules can propose a separate valid playbook. A valid low-confidence answer goes to escalation instead. Firmware, topology and model accuracy remain unvalidated outside simulation.

## Integration gate

```powershell
python -m pytest -q tests/test_diagnosis.py tests/test_guards.py tests/test_safety.py tests/test_mcp.py
python -m pytest -q tests
```

Before enabling a new module, add test fixtures for its actual serialized responses, absent and slow providers, all ten causes, ambiguous evidence, malformed or duplicate fields, fabricated citations, CLI text, mismatched targets, unknown playbooks, invalid scores, low confidence and explicit escalation. Verify that invalid output never reaches a driver, the deterministic fallback still works, and no output can override backup, authorization or verification. Measure model accuracy on separate labeled data before making model claims.
