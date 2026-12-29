# Intelli-Net — Technical & Academic Project Documentation

**Title:** Intelli-Net: A Safety-Guarded, Closed-Loop Self-Healing Network System  
**Department:** Networking and Communications, SRM Institute of Science and Technology  
**Guide:** Dr. K. Venkatesh, Professor  
**Authors:**
- **Tarang Patra** (`RA2311029010026`)
- **Pranav K Roy** (`RA2311029010055`)
- **Karthik Saravanamuthu** (`RA2311029010057`)

---

## Table of Contents

1. [Project Overview & Evolution from Minor Project](#1-project-overview--evolution-from-minor-project)
2. [Research Objectives Coverage](#2-research-objectives-coverage)
3. [System Architecture](#3-system-architecture)
4. [Incident Lifecycle & State Machine](#4-incident-lifecycle--state-machine)
5. [Issue Detection, Root-Cause Catalogue & Allowlisted Playbooks](#5-issue-detection-root-cause-catalogue--allowlisted-playbooks)
6. [MCP Server & Safety Guardrail Specification](#6-mcp-server--safety-guardrail-specification)
7. [Diagnosis Engine & Custom LLM Contract](#7-diagnosis-engine--custom-llm-contract)
8. [Simulated Cisco Catalyst / DNA Center & Network Physics](#8-simulated-cisco-catalyst--dna-center--network-physics)
9. [SQLite WAL Persistence Schema](#9-sqlite-wal-persistence-schema)
10. [NOC Dashboard & Discord Interactive Approval Bot](#10-noc-dashboard--discord-interactive-approval-bot)
11. [Comparative Evaluation Methodology & Results](#11-comparative-evaluation-methodology--results)
12. [Operational Runbooks](#12-operational-runbooks)
13. [Test Suite & Verification Matrix](#13-test-suite--verification-matrix)

---

## 1. Project Overview & Evolution from Minor Project

Enterprise campus networks managed through **Cisco Catalyst Center (DNA Center)** emit continuous device-health scores and expose read-only CLI inspection through Command Runner APIs, yet most operational pipelines stop at **alerting**—leaving root-cause diagnosis, configuration backup, repair execution, and post-change verification entirely manual. Conversely, allowing a Large Language Model (LLM) to send arbitrary CLI commands autonomously risks causing wider outages than the initial fault.

**Intelli-Net** bridges that gap by combining continuous telemetry and counter-delta polling, RCACopilot-style diagnostic evidence collection, strictly constrained playbook selection, risk-tiered human-in-the-loop approvals, mandatory pre-change configuration backups, fresh-telemetry verification, and SHA-256-verified automatic rollback.

| Capability | Minor Project (`NERVE / S.I.C.R.O.`) | Major Project (`Intelli-Net v2.0`) |
| :--- | :--- | :--- |
| **Network Target** | Static JSON mutation (`simulate_failure.py`) + 4 static DevNet sandbox switches | **3-mode driver layer**: Stateful FastAPI DNAC Simulator (`sim`), Owned SSH Lab (`lab`), and Cisco Catalyst / DNA Center (`dnac`) |
| **Fault Classes** | Single threshold (`overallHealth <= 30` or `UNREACHABLE`) | **4 windowed, topology-correlated classes**: High CPU, Packet Loss, Interface Failure, Congestion |
| **Diagnostic Evidence** | Raw single-endpoint `device-health` JSON dict | Health metrics **+ allowlisted IOS-XE `show` outputs + per-interval interface counter deltas + physical neighbor topology** |
| **AI / Diagnosis Output** | Unconstrained free-text explanation (`genai.py`) | **Strict JSON schema** (`playbook_id` enum + cause-to-playbook consistency check + CLI-injection filter + deterministic IOS-XE rules) |
| **Network Tool Boundary** | Direct HTTP calls inside scripts | **7-tool MCP Server** strictly separating 4 Read-Only tools from 3 Guardrail Write tools |
| **Remediation & Safety** | `manual_resolver.py` overwrote JSON back to baseline | **Risk-Tier Gate** → **Device Flash Backup + SHA-256** → **Fixed Playbook Template** → **Fresh Telemetry Verifier** → **Auto-Rollback / Escalation** |
| **Operator Interaction** | One-way Discord webhook (`webhook.py`) | Two-way **Discord Bot** (`discord.py`) with deferred one-tap **Approve Fix / Reject & Escalate / Resolve Escalation** buttons + interactive SVG NOC console |
| **Evaluation** | Single scripted demo run | **12-scenario × 2-mode benchmark harness** measuring Detection Rate, Detection Latency, Diagnosis Accuracy, MTTR, and Verified Rollback Safety |

---

## 2. Research Objectives Coverage

| # | Research Objective (from Major Project Specification) | Implementation Module(s) |
| :-: | :--- | :--- |
| **1** | Detect four common network issues (**high CPU, packet loss, interface failure, congestion**) from DNA Center and device telemetry | `intellinet/collector.py`, `intellinet/detector.py`, `intellinet/parsers.py` |
| **2** | Diagnose each issue automatically using CLI output, interface counters, topology, and an LLM / structured diagnoser | `intellinet/evidence.py`, `intellinet/diagnosis.py`, `intellinet/llm_adapter.py` |
| **3** | Implement allowlisted remediation playbooks for each issue, with a configuration backup before every change | `intellinet/playbooks.py`, `intellinet/mcp_server.py` |
| **4** | Verify each fix with fresh telemetry, roll back automatically if it fails, and escalate to a human operator | `intellinet/safety.py` |
| **5** | Apply risk tiers: low-risk fixes run automatically; higher-risk fixes require one-tap operator approval | `intellinet/safety.py`, `intellinet/discord_bot.py`, `dashboard.py` |
| **6** | Build a simulated DNA Center API and fault-injection lab for safe testing, with drivers for owned SSH labs and Cisco Catalyst Center | `intellinet/sim/`, `intellinet/drivers/`, `intellinet/lab_faults.py`, `lab/` |
| **7** | Evaluate detection time, auto-resolution rate, and MTTR against the monitoring-only baseline and display results on the dashboard | `intellinet/eval.py`, `dashboard.py`, `intellinet/dashboard_component.py` |

---

## 3. System Architecture

```mermaid
flowchart TD
    subgraph ENV["Network Environments"]
        DNAC["Cisco Catalyst / DNA Center (Read-Only REST + Command Runner)"]
        SIM["Simulated DNAC API (FastAPI + IOS-XE Physics)"]
        LAB["Owned Fault-Injection Lab (Netmiko SSH)"]
    end

    subgraph MCP["MCP Server Boundary (intellinet/mcp_server.py)"]
        RO["Read-Only Tools: get_device_health, get_interface_counters, get_topology, run_show_command"]
        WR["Guardrail Write Tools: backup_running_config, apply_playbook, rollback_config"]
    end

    subgraph ENG["Intelli-Net Closed-Loop Engine (intellinet/engine.py)"]
        COL["Telemetry Collector (Counter Deltas)"]
        DET["Windowed Issue Detector (4 Fault Classes + Topology Correlation)"]
        EVC["Evidence Collector (RCACopilot Handlers)"]
        DIA["Diagnoser (Constrained LLM JSON / Deterministic IOS-XE Rules)"]
        RSK["Risk-Tier Gate (Base Risk + Role & Uplink Promotion)"]
        BKP["Pre-Change Flash Backup + SHA-256"]
        EXE["Allowlisted Playbook Executor"]
        VER["Fresh-Telemetry Verifier (Post-Fix Delta Window)"]
        RBK["Auto-Rollback (configure replace + SHA-256 Check)"]
        ESC["Escalate to Human Operator"]
        RES["Incident Resolved"]
    end

    subgraph OPS["Operator & Persistence Layer"]
        DB[("SQLite WAL Store (11 Tables)")]
        BOT["Discord Bot (One-Tap Approve / Reject / Resolve)"]
        UI["Streamlit NOC Console (SVG Topology, Replay, Benchmark, Audit)"]
    end

    ENV <--> RO
    ENV <--> WR
    RO --> COL --> DET --> EVC --> DIA --> RSK
    RSK -- "LOW Risk" --> BKP
    RSK -- "HIGH Risk (Awaiting Approval)" --> BOT
    BOT -- "Approved (Authorized User ID)" --> BKP
    BOT -- "Rejected / Expired" --> ESC
    RSK -- "PB_ESCALATE_ONLY" --> ESC
    BKP --> WR
    BKP --> EXE --> WR
    EXE --> VER
    RO --> VER
    VER -- "Pass" --> RES
    VER -- "Fail" --> RBK --> WR
    RBK --> ESC
    ENG --> DB
    DB <--> BOT
    DB <--> UI
```

### Package Structure (`intellinet/`)

| File | Responsibility |
| :--- | :--- |
| `intellinet/config.py` | Environment-driven `Settings` and `Thresholds` with startup validation (`Settings.validate()`), TLS checks, and secret `repr=False` masking |
| `intellinet/validation.py` | Read-only `show` command allowlist (`normalize_allowed_show`, `driver_show`), hostname validator, and `redact()` secret filter |
| `intellinet/db.py` | Thread-safe WAL SQLite persistence across 11 tables, runtime scope binding (`db.bind`), atomic per-device change locking (`claim_change`), and proposal-scoped approvals |
| `intellinet/causes.py` | Canonical catalogue of 10 root causes across the 4 target issue types plus `UNKNOWN` |
| `intellinet/playbooks.py` | Fixed registry of 8 allowlisted playbooks, cause-to-playbook mapping, and strict interface canonicalization (`GigabitEthernet1/0/x`) |
| `intellinet/parsers.py` | Regex parsers for real Cisco IOS-XE `show interfaces` and `show processes cpu sorted` outputs |
| `intellinet/drivers/` | `NetworkDriver` interface (`base.py`), strictly read-only `DnacHttpDriver` (`dnac_http.py`), `SimDriver` (`sim_driver.py`), and Netmiko `SshLabDriver` + `HybridDnacSshDriver` (`ssh_lab.py`) |
| `intellinet/mcp_server.py` | `NetworkTools` implementation + `MCPServer` (`mcp` v2 SDK) exposing 4 read-only tools and 3 guardrail write tools over stdio or in-process |
| `intellinet/collector.py` | Polls health and interface counters via MCP, computes per-interval packet/error/drop deltas (`loss_pct`, `drop_pct`), and builds topology peer maps |
| `intellinet/detector.py` | Windowed (`consecutive_polls=2`) detector for the 4 issue types with topology root-cause correlation and `fault_holds` suppression |
| `intellinet/evidence.py` | Issue-specific diagnostic handlers collecting CLI outputs, interface counters, device role, and peer link context |
| `intellinet/diagnosis.py` | Local OpenAI-compatible / Ollama JSON-schema diagnoser, Pydantic allowlist validator, low-confidence escalation override, and deterministic IOS-XE rule engine |
| `intellinet/llm_adapter.py` | Zero-privilege boundary (`adapt_team_result`) for plugging in an external/custom diagnosis function without exposing drivers, DB, or credentials |
| `intellinet/safety.py` | `SafetyCoordinator`: `assess_risk`, approval gating/expiry, backup, playbook execution, `[remediated_at, verified_at]` fresh-telemetry verification, `configure replace` rollback, escalation, and operator escalation resolution |
| `intellinet/discord_bot.py` | `discord.py` client with `outbox` dispatcher, rich embeds, immediate `<100 ms` `interaction.response.defer()`, off-thread SQLite (`asyncio.to_thread`), and webhook fallback |
| `intellinet/engine.py` | `SelfHealingEngine` state-machine loop (`closed_loop` and `baseline` modes), signal handling, heartbeats, and 4-fault showcase runner |
| `intellinet/ops.py` | Operational CLI (`validate`, `health`, `metrics`, `init-db`) and structured JSON logging with correlation IDs |
| `intellinet/demo.py` | Isolated single-command panel launcher (`python -m intellinet.demo` / `--check`) using temporary directories |
| `intellinet/lab_faults.py` | Confirmation-gated lab fault injector, read-only DNAC probe (`probe-dnac`), and VPN session recorder (`capture-dnac`) |
| `intellinet/eval.py` | 12-scenario comparative evaluation harness (Baseline vs. Closed-Loop) writing SQLite `eval_results` and CSV reports |
| `intellinet/sim/` | Stateful 5-switch campus network simulator (`model.py`), IOS-XE CLI + `configure replace` interpreter (`cli.py`), and FastAPI DNAC-compatible server (`server.py`) |
| `intellinet/ui/` & `dashboard.py` | Custom Streamlit v2 interactive topology & recovery-replay component (`network.js`, `network.css`, `dashboard_component.py`, `dashboard_data.py`) + full NOC console |

---

## 4. Incident Lifecycle & State Machine

```mermaid
stateDiagram-v2
    [*] --> OPEN: Consecutive polls >= 2
    OPEN --> ALERTED: mode == baseline
    ALERTED --> RESOLVED: Manual engineer closure
    OPEN --> DIAGNOSED: Evidence collected & playbook selected
    DIAGNOSED --> ESCALATED: Playbook == PB_ESCALATE_ONLY
    DIAGNOSED --> REMEDIATING: Risk == LOW (atomic device lock)
    DIAGNOSED --> AWAITING_APPROVAL: Risk == HIGH
    AWAITING_APPROVAL --> REMEDIATING: Operator APPROVED (within timeout & matching proposal)
    AWAITING_APPROVAL --> ESCALATED: Operator REJECTED or approval EXPIRED
    REMEDIATING --> VERIFYING: Flash backup saved & playbook executed
    REMEDIATING --> ESCALATED: Driver/guardrail error (with rollback if write started)
    VERIFYING --> RESOLVED: Fresh telemetry passes after verify_wait_s
    VERIFYING --> ROLLED_BACK: Fresh telemetry fails
    ROLLED_BACK --> ESCALATED: configure replace + SHA-256 verified
    ESCALATED --> RESOLVED: Human operator repairs fault & fresh telemetry passes
```

---

## 5. Issue Detection, Root-Cause Catalogue & Allowlisted Playbooks

### 5.1 Detection Thresholds & Windowing

To prevent transient spikes from triggering unnecessary network changes, `IssueDetector` requires **`CONSECUTIVE_POLLS = 2`** consecutive abnormal observations before opening an incident:

1. **`HIGH_CPU`**: `cpuUtilization >= 80.0%` (`CPU_HIGH_PCT`). Verified resolved only when fresh CPU drops to `<= 70.0%` (`CPU_OK_PCT`).
2. **`INTERFACE_FAILURE`**: Provisioned or previously-up port has `oper_status == "down"` (`disabled`, `err-disabled`, or `notconnect`).
   - *Unused-port filter*: Unprovisioned ports left administratively shut from boot (empty description, never seen `up`, not an inter-switch link) do not generate false alarms.
   - *Topology root-cause correlation*: When an inter-switch link goes down because switch A's port is `admin_status == DOWN` or `err-disabled`, switch B's far-end port sees `admin_status == UP, notconnect`. `IssueDetector` correlates `peer_map` so only **one root-cause incident** opens on switch A.
3. **`PACKET_LOSS`**: Operational port has per-interval `in_errors + out_errors > 0` and windowed error ratio `loss_pct >= 1.0%` (`LOSS_PCT`). Using **per-interval counter deltas** (`cur - prev`) matches real Cisco IOS-XE hardware where cumulative interface counters do not decrement after a fix.
4. **`CONGESTION`**: Operational port has per-interval `out_drops > 0` and (`drop_pct >= 0.5%` or `util_pct >= 90.0%`).

### 5.2 Complete Root-Cause & Playbook Matrix

The LLM / diagnoser **never outputs CLI commands**. It selects a `playbook_id` from the fixed `PLAYBOOKS` registry:

| Issue Class | Root Cause Category | Diagnostic Evidence Signature | Allowlisted Playbook ID | Base Risk | Rendered IOS-XE Commands |
| :--- | :--- | :--- | :--- | :-: | :--- |
| `HIGH_CPU` | `DEBUG_ENABLED` | `show debugging` shows packet debug on; `Logger` / `IP Input` dominate CPU | `PB_DISABLE_DEBUG` | `LOW` | `undebug all` *(exec)* |
| `HIGH_CPU` | `CONTROL_PLANE_FLOOD` | `ARP Input >= 20%` in `show processes cpu sorted` or `%CPUQ-4-HIGH_RATE` syslog | `PB_APPLY_COPP` | `HIGH` | `control-plane` → `service-policy input INTELLINET-COPP` → `end` |
| `HIGH_CPU` | `RUNAWAY_PROCESS` | Single daemon (e.g. `SNMP ENGINE`) hogs CPU with no active debug or punt flood | `PB_ESCALATE_ONLY` | `LOW` *(no write)* | *None — immediate human escalation* |
| `INTERFACE_FAILURE` | `ADMIN_SHUTDOWN` | Interface `administratively down` (`shutdown` in interface running-config) | `PB_INTF_NO_SHUT` | `LOW` *(HIGH on uplink)* | `interface <If>` → `no shutdown` → `end` |
| `INTERFACE_FAILURE` | `ERR_DISABLED` | `(err-disabled)` in `show interfaces` / `show interfaces status err-disabled` (`bpduguard`) | `PB_INTF_ERRDISABLE_RECOVER` | `HIGH` | `interface <If>` → `shutdown` → `no shutdown` → `end` |
| `INTERFACE_FAILURE` | `PHYSICAL_LINK_DOWN` | `admin_status == UP`, `oper_status == down (notconnect)` (unplugged cable / dead SFP) | `PB_ESCALATE_ONLY` | `LOW` *(no write)* | *None — immediate human escalation* |
| `PACKET_LOSS` | `DUPLEX_MISMATCH` | `Half-duplex`, rising `late_collisions` / `runts`, `%CDP-4-DUPLEX_MISMATCH` syslog | `PB_INTF_AUTONEG` | `LOW` *(HIGH on uplink)* | `interface <If>` → `duplex auto` → `speed auto` → `end` |
| `PACKET_LOSS` | `PHYSICAL_MEDIA_ERRORS` | `Full-duplex` link accumulating `CRC` / `in_errors` with `0` late collisions | `PB_ESCALATE_ONLY` | `LOW` *(no write)* | *None — immediate human escalation* |
| `CONGESTION` | `BULK_TRAFFIC_UNSHAPED` | High `out_drops` at full speed with no egress `service-policy output` attached | `PB_APPLY_QOS_SHAPE` | `LOW` | `interface <If>` → `service-policy output INTELLINET-SHAPE-BULK` → `end` |
| `CONGESTION` | `SPEED_MISCONFIG` | Interface hard-set to `speed 100` / `speed 10`, saturating under normal load | `PB_RESTORE_SPEED_AUTO` | `HIGH` | `interface <If>` → `speed auto` → `duplex auto` → `end` |

### 5.3 Dynamic Blast-Radius Risk Promotion

Even if a playbook has `base_risk = LOW` (such as `PB_INTF_NO_SHUT` or `PB_INTF_AUTONEG`), `assess_risk()` automatically promotes it to **`HIGH` risk** (requiring one-tap operator approval) whenever:
- The target device's topology role is non-access (e.g., `DISTRIBUTION` / `CORE`, or `UNKNOWN`), **or**
- The target port is an **inter-switch trunk/uplink** (`bundle.neighbor is not None`) and the playbook modifies link state or speed/duplex negotiation.

---

## 6. MCP Server & Safety Guardrail Specification

`intellinet/mcp_server.py` registers 7 tools using the official Python `mcp` SDK (`MCPServer`):

### 6.1 Read-Only Tools
1. **`get_device_health(incident_id=None)`** — Polls `/dna/intent/api/v1/device-health` (or SSH health summary).
2. **`get_interface_counters(device, incident_id=None)`** — Parses `show interfaces` into structured rates and error/drop counters.
3. **`get_topology(incident_id=None)`** — Polls `/dna/intent/api/v1/topology/physical-topology` (nodes and inter-switch links).
4. **`run_show_command(device, command, incident_id=None)`** — Enforces an exact read-only allowlist (`show version`, `show processes cpu [sorted]`, `show interfaces [<If>|status|status err-disabled|counters errors]`, `show ip interface brief`, `show logging`, `show debugging`, `show policy-map [control-plane|interface <If>]`, `show running-config interface <If>`, `show cdp neighbors`).
   - Rejects pipes (`|`), semicolons (`;`), newlines, backticks, and **blocks full `show running-config`** from read-only/LLM callers so device secrets cannot leak into model prompts.

### 6.2 Guardrail Write Tools & Invariants
5. **`backup_running_config(device, incident_id)`** — Verifies `device` is in `WRITE_ALLOWLIST`, copies `running-config` to a unique `flash:intellinet-pre-inc<id>-<nonce>.cfg` file on the switch, confirms CLI copy output, computes the `running-config` **SHA-256** digest, and stores only metadata + hash in SQLite (`[stored on device only]`).
6. **`apply_playbook(device, playbook_id, backup_id, params, incident_id, require_approval)`** — Refuses execution unless:
   - `device` is in `WRITE_ALLOWLIST`,
   - `incident_id` is in `REMEDIATING` state and its `playbook_id` / `playbook_params` match the engine's recorded plan,
   - `backup_id` belongs to the **same `device` and `incident_id`**, and the pre-change running-config SHA-256 still matches the backup,
   - For `HIGH` risk actions, `db.authorized(incident_id)` confirms a non-expired `APPROVED` record in `approval_scope` matching the exact `[device, issue_type, interface, cause, playbook_id, params, risk, mode]` proposal tuple.
7. **`rollback_config(device, backup_id, incident_id)`** — Executes `configure replace flash:<file> force` over SSH, re-fetches `show running-config`, and compares its SHA-256 against the pre-change backup (`hash_verified: True | False`).

> **Controller Read-Only Rule:** `DnacHttpDriver` raises `ReadOnlyDriverError` on all write methods. Real Cisco Catalyst / DNA Center Command Runner is strictly read-only; device configuration changes only travel over `SshLabDriver` (or `SimDriver` in simulation).

---

## 7. Diagnosis Engine & Custom LLM Contract

`Diagnoser` (`intellinet/diagnosis.py`) supports three interchangeable modes controlled by `LLM_PROVIDER`:

1. **`rules` (Deterministic Default)**: Grounded IOS-XE CLI and counter analysis (`diagnose_with_rules`) covering all 10 root causes with zero external dependencies.
2. **`ollama` / `openai_compatible` (Local LLM Server)**: Sends `EvidenceBundle` to a local server (e.g. `http://localhost:11434/v1` running `qwen2.5:7b-instruct` or a fine-tuned `Qwen2.5-1.5B-Instruct` GGUF) using constrained JSON Schema (`playbook_id` enum).
3. **Plug-in Team Module (`intellinet/llm_adapter.py`)**: Exposes `engine.diagnoser.team_module = diagnose_evidence`, accepting a plain copy of the evidence dictionary (with no DB, driver, or secrets) and validating its 6-key JSON string (`root_cause_category`, `confidence`, `explanation`, `playbook_id`, `evidence_references`, `escalation_recommended`).

**Defense-in-Depth on Model Output:**
- Rejects duplicate JSON keys, oversized payloads (`>16 KB`), CLI command tokens inside `explanation` or citations, mismatched `(root_cause_category, playbook_id)` pairs, and retargeted interfaces.
- Any transport, timeout, or validation error discards the model output, audits `llm_fallback_to_rules`, and falls back to `diagnose_with_rules` (`diagnosis_source = "llm->rules"`).
- Any valid response with `confidence < LLM_MIN_CONFIDENCE` (`0.6`) is overridden to `PB_ESCALATE_ONLY`.

---

## 8. Simulated Cisco Catalyst / DNA Center & Network Physics

`intellinet/sim/` implements a **stateful 5-switch campus topology** (`dist1` distribution switch wired via `GigabitEthernet1/0/1..4` trunks to `sw1`–`sw4` access switches on `GigabitEthernet1/0/1`, plus provisioned host access ports `GigabitEthernet1/0/5..8`).

### REST Endpoints (`intellinet/sim/server.py`)

| Method & Path | Role |
| :--- | :--- |
| `POST /dna/system/api/v1/auth/token` | Issues `X-Auth-Token` (supports optional HTTP Basic Auth) |
| `GET /dna/intent/api/v1/network-device` | Managed switch inventory (UUIDs, management IPs, roles, OS versions) |
| `GET /dna/intent/api/v1/device-health` | Live CPU %, memory %, link-error health, link availability, overall health |
| `GET /dna/intent/api/v1/interface/network-device/{id}` | Per-port admin/oper status, speed, duplex, port mode |
| `GET /dna/intent/api/v1/topology/physical-topology` | Physical nodes and inter-switch trunk link states |
| `POST /dna/intent/api/v1/network-device-poller/cli/read-request` | Read-only Command Runner (blacklists non-`show` commands) |
| `GET /dna/intent/api/v1/task/{taskId}` & `/file/{fileId}` | Asynchronous Command Runner task/file retrieval |
| `GET /healthz` | Liveness/readiness probe (`{"ready": true, "simulated": true}`) |
| `POST /sim/faults` & `POST /sim/faults/clear` | Inject or clear simulated physical/software faults |
| `POST /sim/ssh/{device}` | Emulated lab SSH session (`exec` and atomic `config` modes, including `copy running-config flash:...` and `configure replace`) |

### Cause → Effect Physics (Why Verification & Rollback Are Real)
Metrics are computed dynamically from switch state over elapsed time `dt`:
- Enabling `INTELLINET-SHAPE-BULK` polices bulk (`DSCP CS1`) traffic to 15% of link speed—clearing output drops when bulk traffic caused congestion, **but failing to clear drops** under `priority_overload` (`1100 Mbps` non-bulk load on a `1 Gbps` port), which honestly triggers **Verifier Failure → Auto-Rollback → Human Escalation**.
- Bouncing an `err-disabled` port clears `bpduguard`, **unless** `persistent=True` (physical STP loop still attached), in which case BPDU Guard re-trips 3 seconds after `no shutdown`, causing the 20-second fresh-telemetry check to fail, roll back, and escalate.

---

## 9. SQLite WAL Persistence Schema

All processes share a WAL-mode SQLite database (`intellinet/db.py`) scoped via `runtime(key='scope')` so simulation, baseline, lab, and Catalyst Center runs never cross-contaminate tickets:

| Table | Primary Purpose & Key Columns |
| :--- | :--- |
| `runtime` | Stores DB scope binding (`[target, mode, runtime]`) and engine liveness heartbeats |
| `telemetry_samples` | Time-series health, CPU %, memory %, and JSON per-interface counters + deltas |
| `incidents` | Full lifecycle timestamps (`fault_injected_at`, `detected_at`, `diagnosed_at`, `approved_at`, `remediated_at`, `verified_at`, `closed_at`), `detection_time_s`, `mttr_s`, diagnosis, risk reasons, `backup_id`, `verify_result`, `resolution` |
| `evidence` | Collected `topology`, `counters`, and allowlisted `cli` outputs per `incident_id` |
| `config_backups` | Pre-change `device_file` (`flash:...`), `sha256` digest, timestamp, and device binding |
| `approvals` | Operator approval requests and decisions (`PENDING`, `APPROVED`, `REJECTED`, `EXPIRED`, `decided_by`, `channel`) |
| `approval_scope` | Cryptographic/exact proposal snapshot and `expires_at` deadline bound to `approval_id` |
| `fault_holds` | Prevents an escalated persistent fault `(device, issue_type, interface)` from re-opening duplicate tickets until observed healthy |
| `outbox` | Transactional notification queue (`ALERT`, `APPROVAL_REQUEST`, `RESOLVED`, `ROLLBACK`, `ESCALATION`) consumed by Discord |
| `audit_log` | Immutable step-by-step audit trail (`ts`, `incident_id`, `stage`, `actor`, `action`, `ok`, `detail`) |
| `eval_results` | Per-trial benchmark metrics (`run_id`, `mode`, `scenario`, `detected`, `detection_time_s`, `diagnosis_correct`, `outcome`, `mttr_s`, `rolled_back`) |

---

## 10. NOC Dashboard & Discord Interactive Approval Bot

### 10.1 Streamlit NOC Console (`dashboard.py` + `intellinet/ui/`)
- **Interactive Campus Topology Map**: Renders `DIST1` and `SW1`–`SW4` SVG switch racks and uplink trunks color-coded by live state (`Link up`, `Link down`, `Congested`), plus an incident inspector and 5-chapter **Recovery Replay** chart.
- **Non-Blocking Render Sync**: Passes a monotonic render sequence (`seq`), a 2-second `aria-busy` safety unlock timer, and automatic 4-second live background polling in `service` mode.
- **Operator Controls**: Supports fault injection presets, one-tap **Approve fix / Reject**, **Resolve escalation** (repairs simulated escalated faults and verifies fresh telemetry before closing), benchmark execution, and native keyboard-accessible diagnostic tables.

### 10.2 Discord Bot (`intellinet/discord_bot.py`)
- Polls `outbox` off-thread (`asyncio.to_thread`) and posts color-coded embeds.
- Handles button interactions centrally in `on_interaction` (`intellinet:approve:<id>`, `intellinet:reject:<id>`, `intellinet:resolve:<id>`), calling `await interaction.response.defer()` immediately (`<100 ms`) so concurrent multi-fault database writes never trip Discord's 3-second interaction timeout, and enforces `DISCORD_APPROVER_IDS` (default-deny when empty).

---

## 11. Comparative Evaluation Methodology & Results

`python -m intellinet.eval` runs **12 fault scenarios** across two independent modes on identical virtual networks:
- **Monitoring-Only Baseline (`mode="baseline"`)**: Uses the minor project's threshold detector (`overallHealth <= 30` or unreachable), records diagnosis and alert only, performs zero automated writes, and models manual engineer repair at `480 s` (`8 min`) for detected fixable faults.
- **Intelli-Net (`mode="closed_loop"`)**: Uses 2-poll windowed multi-metric + counter-delta detection (`15 s` poll interval, faults injected mid-interval at `7.5 s`), `15 s` modeled operator approval latency for high-risk actions, and a `20 s` post-fix verification window.

### Recorded Benchmark Summary (12 Scenarios × 2 Modes = 24 Trials)

| Metric | Monitoring-Only Baseline | Intelli-Net (Closed-Loop) | Notes |
| :--- | :---: | :---: | :--- |
| **Faults Detected** | `3 / 12` (`25.0%`) | **`12 / 12` (`100.0%`)** | Legacy `overallHealth <= 30` misses packet loss, congestion, and single access-port shutdowns |
| **Mean Detection Time (detected cases)** | `7.5 s` *(1-poll threshold)* | **`22.5 s`** *(2-poll window)* | Windowing trades 1 extra poll to suppress single-sample false positives |
| **Diagnosis Accuracy (detected cases)** | `100.0%` *(rules)* | **`100.0%`** *(rules)* | Grounded in CLI + counter + topology handlers across the 12-case catalogue |
| **Unattended Zero-Touch Repairs** | `0` | **`4`** | Low-risk scoped fixes (`PB_DISABLE_DEBUG`, access `PB_INTF_NO_SHUT`, `PB_INTF_AUTONEG`, `PB_APPLY_QOS_SHAPE`) |
| **Operator-Approved High-Risk Repairs** | `0` | **`4`** | `PB_APPLY_COPP`, uplink `PB_INTF_NO_SHUT`, `PB_INTF_ERRDISABLE_RECOVER`, `PB_RESTORE_SPEED_AUTO` |
| **Resolution Rate (8 software-fixable cases)** | `0.0%` *(manual only)* | **`100.0%` (`8 / 8`)** | `66.7%` (`8 / 12`) across all trials including physical cable faults & persistent loops |
| **Mean Time To Resolve — MTTR (resolved cases)** | `480.0 s` *(assumed manual)* | **`27.5 s`** *(virtual time)* | `20.0 s` unattended / `35.0 s` with 15 s approval delay |
| **Failed-Fix Auto-Rollback Verification** | N/A | **`2 / 2` (`100.0%`)** | Both persistent STP loop and priority overload restored pre-change SHA-256 and escalated |
| **Physical Fault Zero-Touch Safety** | N/A | **`2 / 2` (`0` writes)** | Unplugged cable and bad-optic CRC escalated immediately without modifying config |

---

## 12. Operational Runbooks

### Runbook A — One-Command Isolated Panel Demo (Offline, Zero Setup)
```powershell
python -m pip install -r requirements.txt
python -m intellinet.demo
```
Creates an isolated temporary database, runs configuration validation, executes the 24-trial benchmark and 4-fault showcase, verifies outcomes, and launches the NOC console at `http://127.0.0.1:8501`.

### Runbook B — Live 4-Terminal Service Mode with Discord Approval Bot
1. Copy `.env.example` to `.env` and set:
   ```env
   TARGET_MODE=sim
   ENGINE_MODE=closed_loop
   DASHBOARD_RUNTIME=service
   DB_PATH=service.db
   POLL_INTERVAL_S=5
   VERIFY_WAIT_S=10
   DISCORD_BOT_TOKEN=<your_bot_token>
   DISCORD_CHANNEL_ID=<numeric_channel_id>
   DISCORD_APPROVER_IDS=<your_numeric_discord_user_id>
   ```
2. Validate configuration and initialize `service.db`:
   ```powershell
   python -m intellinet.ops validate
   python -m intellinet.ops init-db
   python -m intellinet.eval
   ```
3. Run one service per terminal:
   ```powershell
   # Terminal 1 — Simulated Cisco Catalyst / DNA Center
   python -m intellinet.sim.server

   # Terminal 2 — Closed-Loop Self-Healing Engine
   python -m intellinet.engine

   # Terminal 3 — Interactive Discord Bot
   python -m intellinet.discord_bot

   # Terminal 4 — Streamlit NOC Console
   python -m streamlit run dashboard.py --server.address=127.0.0.1
   ```

### Runbook C — Cisco Catalyst Center Reservable Sandbox (DevNet VPN `10.10.20.85`)
1. Connect **Cisco Secure Client (AnyConnect)** to your reserved DevNet Catalyst Center Sandbox *(tip: use a phone mobile hotspot if campus Wi-Fi blocks IPsec/DTLS VPN tunnels)*.
2. Configure `.env` for read-only Catalyst Center polling (self-signed SSL permitted on private VPN IP `10.10.20.85`):
   ```env
   TARGET_MODE=dnac
   DASHBOARD_RUNTIME=service
   DB_PATH=catalyst_live.db
   DNAC_BASE_URL=https://10.10.20.85
   DNAC_USERNAME=<sandbox_username>
   DNAC_PASSWORD=<sandbox_password>
   DNAC_VERIFY_SSL=false
   WRITE_ALLOWLIST=
   ```
3. Probe and capture live telemetry + Command Runner outputs into `catalyst_live.db`:
   ```powershell
   python -m intellinet.lab_faults probe-dnac
   python -m intellinet.lab_faults capture-dnac --db catalyst_live.db
   ```
4. View `catalyst_live.db` live (or offline later even after disconnecting the VPN):
   ```powershell
   python -m streamlit run dashboard.py --server.address=127.0.0.1
   ```

### Runbook D — Local LLM via Ollama (Zero Cloud API)
1. Install [Ollama](https://ollama.com/) and pull a compact instruct model (or load a custom QLoRA fine-tuned GGUF via `ollama create intellinet-rca -f Modelfile`):
   ```powershell
   ollama pull qwen2.5:7b-instruct
   ```
2. Update `.env`:
   ```env
   LLM_PROVIDER=ollama
   LLM_BASE_URL=http://localhost:11434/v1
   LLM_MODEL=qwen2.5:7b-instruct
   ```

### Runbook E — Docker Compose Stack
```powershell
docker compose up --build
```
Starts `database` (one-shot init), `simulator` (private internal network), `engine`, and `dashboard` (`http://127.0.0.1:8501`) as non-root UID `10001` with `cap_drop: ALL` and `no-new-privileges`.

---

## 13. Test Suite & Verification Matrix

Run the complete automated test suite in an isolated environment:

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTEST_ADDOPTS='-p no:cacheprovider'
$env:LLM_PROVIDER='rules'
$env:DISCORD_WEBHOOK_URL=''
$env:DISCORD_BOT_TOKEN=''
$env:TARGET_MODE='sim'
$env:PYTHON_DOTENV_DISABLED='1'
python -m pytest -q tests
```

| Test Module | What It Verifies |
| :--- | :--- |
| `tests/test_db.py` | Incident lifecycle, de-duplication, SHA-256 backups, approval decisions, outbox, secret-free defaults |
| `tests/test_sim.py` | DNAC auth/health/interfaces/topology endpoints, Command Runner read-only blacklisting, 4-class fault physics, `configure replace` rollback |
| `tests/test_mcp.py` | 7 MCP tool registrations, `show` allowlist enforcement, `WRITE_ALLOWLIST`, backup requirement, high-risk approval enforcement, hash-verified rollback |
| `tests/test_detector.py` | Zero false alarms on healthy baseline, 2-poll windowing, topology correlation on trunk shutdowns, active ticket de-duplication |
| `tests/test_diagnosis.py` | All 10 root causes diagnosed from CLI + counter evidence, JSON schema enforcement, raw-CLI rejection & rule fallback, low-confidence escalation |
| `tests/test_safety.py` | Low-risk auto-healing, uplink high-risk promotion, approval timeout expiry, failed-fix auto-rollback, physical fault zero-touch escalation, fresh-telemetry operator escalation resolution |
| `tests/test_discord.py` | Embed formatting, `DISCORD_APPROVER_IDS` authorization, concurrent deferred button interactions (`on_interaction`), webhook fallback |
| `tests/test_engine.py` | End-to-end 4-fault closed-loop showcase and monitoring-only baseline isolation |
| `tests/test_lab.py` | Netmiko SSH lab driver, hybrid DNAC-read + SSH-write workflow, confirmation gate, private VPN SSL validation, offline Catalyst Center capture |
| `tests/test_eval.py` | 12-scenario × 2-mode comparative benchmark, 100% rollback safety, CSV export |
| `tests/test_guards.py` | Command/parameter injection boundaries, default-deny approvals, backup reuse prevention, rollback failure handling, LLM adapter boundary, secret redaction |
| `tests/test_operations.py` | Invalid config rejection, health probes, heartbeat liveness, SQL metrics aggregation, bounded HTTP/SSH retries, graceful shutdown |
| `tests/test_deployment.py` | Hardened Docker Compose topology and isolated demo environment scrubbing |
| `tests/test_panel.py` & `tests/test_dashboard.py` | Streamlit `AppTest` verification of embedded/service modes, pause-and-verify rollback, rejection zero-write guarantee, replay series, and unauthorized approval blocking |
| `tests/service_smoke.py` | End-to-end multi-process smoke test launching live HTTP simulator, engine, and Streamlit server subprocesses on loopback |
