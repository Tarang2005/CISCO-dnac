# Intelli-Net

Intelli-Net is a single-engine academic prototype for diagnosing network faults and checking whether a bounded repair helped. A stateful five-switch simulator is the default demonstration. It changes device state, generates counters and CLI evidence, and lets the same engine verify successful repairs and respond to failures.

**Evidence boundary** — Tests cover simulation, simulated HTTP services and fake SSH sessions. No physical Cisco device, live DNA Center, production LLM or live Discord workspace was validated. The results below describe the supplied scenarios only.

[Full Technical Documentation](DOCUMENTATION.md) · [Panel walkthrough](PANEL_DEMO.md) · [Panel FAQ](PANEL_FAQ.md) · [LLM contract](LLM_INTEGRATION.md) · [Gap analysis and validation log](GAP_REPORT.md)

## Start the demo in PowerShell

Run from the repository root. Python 3.13 was used for the checks.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m intellinet.demo
```

After installation, the last command is the entire panel startup. It creates a fresh temporary directory, prints its path, disables dotenv loading and outbound integrations, selects rules, runs the benchmark and showcase, checks the recorded outcomes and starts Streamlit on [localhost:8501](http://127.0.0.1:8501). The run directory is retained for inspection. Stop with Ctrl+C. Use `python -m intellinet.demo --check` for the same verification without a browser.

Each showcase starts with two automatic repairs, one **scripted** approval and one failed verification followed by configuration restoration and escalation. Each new dashboard process starts a fresh virtual network. The stored tickets describe prior runs. Use the sidebar to demonstrate an **interactive** approval and inspect the resulting evidence.

## How the system works

```text
Simulator HTTP  /  owned lab SSH  /  read-only DNAC
          ↓
NetworkTools → collector → detector → evidence → rules or constrained JSON
          ↑                                         ↓
   fixed playbook ← flash backup ← risk decision and approval
          ↓
   stabilization → fresh poll → resolved
                              ↘ restore, compare SHA-256, escalate
          ↓
SQLite WAL → dashboard, audit history, metrics and optional Discord outbox
```

- `intellinet/sim/` models four access switches and a distribution switch. The simulator is stateful and deterministic for a fixed clock, fault sequence and inputs. IDs, timestamps and wall-clock service runs vary. It implements the subset of controller and IOS-style behavior used here.
- `collector.py` and `detector.py` use CPU samples, interface state, error and drop deltas, consecutive polls and topology correlation. The packet-loss indicator is an error-counter ratio, not a measured end-to-end loss test.
- `evidence.py` records interface counters, neighbor context and allowlisted show output. `diagnosis.py` supports the existing compatible chat interface and deterministic rules. `llm_adapter.py` defines the handoff to the LLM team. The optional model does not have a command channel.
- `safety.py`, `playbooks.py` and `mcp_server.py` control the transition from diagnosis to action. The engine calls the tool implementation in process. The seven-tool stdio server is optional.
- `db.py` stores telemetry, tickets, evidence, backup metadata, approval scope, events, evaluation rows, fault holds and service state. `dashboard.py` exposes the incident timeline, decision, outcome, history and benchmark.
- Root-level `engine.py`, `poller.py`, `genai.py`, the JSON examples and `incidents.db` belong to the older project. Those scripts have separate storage and external integrations. Use the **module** commands here for the guarded system.

## Safety and trust model

| Risk | Control and residual limitation |
|---|---|
| Untrusted user or model content | Read commands use exact patterns. Write templates accept only the registered parameters. The diagnosis contract rejects unexpected fields, cause/playbook mismatches, target changes and unsafe text. Free text is never sent to the CLI. Schema validity alone cannot establish that a diagnosis is true. |
| Unauthorized change | The device must be in `WRITE_ALLOWLIST`. Non-access roles, inherently risky actions and disruptive uplink changes require approval. The service checks the plan, device, backup, risk and expiry. A missing or changed proposal fails closed. An empty Discord approver list authorizes nobody. |
| Competing actions | The engine claims one change per device in SQLite. An escalated fault is held until a healthy observation. Keep one engine per database. A restart during an ambiguous write needs manual review. |
| Failed remediation | Copy running configuration to a unique flash file, check the device response, record the running-config SHA-256 and recheck before applying. A fresh poll follows stabilization. Missing or invalid verification fails. Attempt restoration on failure and compare the new hash. Escalate even if restoration succeeds. A matching hash concerns configuration only. |
| Secret disclosure | Configure secrets outside source control. New SQLite backups contain metadata and a hash only. Application logs omit raw exceptions, CLI text and URLs. Treat evidence, old backups, device flash, existing databases, exports and the outbox as sensitive. Text filtering cannot guarantee removal of arbitrary secrets from external data. |
| Untrusted clients | Keep the dashboard, simulator and SQLite directory private. Local simulation allows clicks by default. Connected lab/DNAC approvals require a configured operator credential or authorized Discord account. A shared credential identifies a role, not a unique person. The Python driver API, host, inventory, environment and SQLite writers are trusted. |

The read-only DNAC driver refuses configuration commands. A hybrid configuration sends changes over SSH to the configured lab. Operators must verify the inventory mapping independently. A running-config restore cannot reconnect cables, remove a loop, restore every runtime debugging flag or undo unrelated device changes safely.

## Other local workflows

For an editable configuration template, copy it only if you have no existing file.

```powershell
if (-not (Test-Path -LiteralPath .env)) { Copy-Item -LiteralPath .env.example -Destination .env }
python -m intellinet.ops validate
```

The original standalone workflow remains available. Use a fresh path to avoid mixing old results with a new run.

```powershell
$env:DB_PATH = Join-Path $env:TEMP ("intellinet-" + [guid]::NewGuid() + ".db")
$env:TARGET_MODE = "sim"
$env:ENGINE_MODE = "closed_loop"
$env:DASHBOARD_RUNTIME = "embedded"
$env:LLM_PROVIDER = "rules"
python -m intellinet.eval
python -m intellinet.engine --demo
python -m streamlit run dashboard.py --server.address=127.0.0.1
```

For **separate live services** (including the interactive **Discord Approval Bot**), set `TARGET_MODE=sim`, `DASHBOARD_RUNTIME=service`, `DB_PATH=service.db`, `LLM_PROVIDER=rules`, `POLL_INTERVAL_S=5`, `VERIFY_WAIT_S=10`, and `DISCORD_BOT_TOKEN` + `DISCORD_CHANNEL_ID` + `DISCORD_APPROVER_IDS` in `.env` (leave `DISCORD_WEBHOOK_URL` blank when using the bot). Start one command per terminal:

```powershell
python -m intellinet.sim.server
python -m intellinet.engine
python -m intellinet.discord_bot
python -m streamlit run dashboard.py --server.address=127.0.0.1
```

In `service` mode the Network overview auto-refreshes every 4 seconds (pausing while you pick a scenario on the **Simulate fault** screen). High-risk actions post one-tap **Approve Fix / Reject & Escalate** buttons to Discord (using immediate deferred acknowledgements so concurrent faults never trip Discord's 3-second interaction timeout). Escalated simulated faults can also be cleared and verified with fresh telemetry via **Resolve escalation** in the dashboard or Discord. The service engine uses wall time and finishes its current cycle on Ctrl+C or SIGTERM. `python -m intellinet.engine --once` performs one cycle and exits.

A database is bound to its target, engine mode and runtime. Use a separate file for each environment, controller and lab. If a legacy file contains pending tickets, preserve it for review and start with a fresh path. Restart services after configuration changes. Never run the embedded dashboard against a service database.

## Docker Compose

```powershell
docker compose config --quiet
docker compose up --build
```

Open [localhost:8501](http://127.0.0.1:8501). Compose selects simulation and rules explicitly. It does not mount your local configuration, database or lab inventory. A one-shot `database` service initializes SQLite. Its successful exit is expected. The engine and dashboard share the `state` volume, including the WAL and evaluation directory. The simulator has no published port. The dashboard is published on loopback only. The image runs as UID 10001.

```powershell
docker compose ps --all
docker compose exec dashboard python -m intellinet.ops health
docker compose exec engine python -m intellinet.ops metrics
docker compose down
```

Stopping the stack preserves SQLite. Simulator memory and flash disappear on restart. Finish pending actions first. Inspect interrupted incidents before resuming. The Compose file and Dockerfile were parsed locally. An unavailable Docker daemon prevented image build and container validation.

## Configuration reference

Environment variables override `.env`. The table describes [.env.example](.env.example). Assembly of settings validates formats, ranges, URL credentials, inventory membership and required fields. Validation does not connect to a device.

| Variables | Meaning |
|---|---|
| `TARGET_MODE`, `ENGINE_MODE`, `DASHBOARD_RUNTIME` | `sim / lab / dnac`, `closed_loop / baseline`, `embedded / service`. Only sim supports embedded. |
| `DB_PATH`, `EVAL_DIR` | SQLite path with existing parent, and CSV destination. Use a local disk with restricted permissions. |
| `WRITE_ALLOWLIST` | Comma-separated device names. Explicitly empty disables changes. An embedded sim with no setting uses its five simulated devices. The service defaults to no writes when unset. |
| `SIM_BASE_URL`, `SIM_HOST`, `SIM_PORT` | Client URL, bind address and port. Local defaults use 127.0.0.1 and 8800. |
| `SIM_USERNAME`, `SIM_PASSWORD` | Optional paired credentials for the HTTP simulator. Keep it private even with these enabled. |
| `POLL_INTERVAL_S`, `VERIFY_WAIT_S`, `APPROVAL_TIMEOUT_S` | 15, 20 and 600 seconds. The next poll performs verification. |
| `CPU_HIGH_PCT`, `CPU_OK_PCT`, `CONSECUTIVE_POLLS` | 80% trigger, 70% recovery and two polls by default. |
| `LOSS_PCT`, `CONGESTION_DROP_PCT`, `CONGESTION_UTIL_PCT` | 1%, 0.5% and 90%. Congestion requires actual output drops. |
| `HTTP_TIMEOUT_S`, `SSH_TIMEOUT_S`, `RETRIES` | 10 s, 15 s, one retry. Range 0–3 for read/connection and model retries. Device writes are never automatically replayed. |
| `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, `LLM_TIMEOUT_S`, `LLM_MIN_CONFIDENCE` | Template uses rules, 10 s and 0.6. Without the template the existing optional Ollama client defaults to a 60 s timeout. Compatible chat is experimental. |
| `DISCORD_BOT_TOKEN`, `DISCORD_CHANNEL_ID`, `DISCORD_APPROVER_IDS`, `DISCORD_WEBHOOK_URL` | Optional bot with numeric channel and authorized IDs, or HTTPS webhook for notifications. Delivery retries can duplicate alerts. |
| `DASHBOARD_APPROVAL_TOKEN` | Optional shared simulation credential. Required for a lab/DNAC dashboard to record a decision. Keep connected dashboards behind authenticated, encrypted access. |
| `LAB_INVENTORY`, `LAB_USERNAME`, `LAB_PASSWORD` | Local SSH inventory and credentials for an authorized lab only. |
| `DNAC_BASE_URL`, `DNAC_USERNAME`, `DNAC_PASSWORD`, `DNAC_VERIFY_SSL` | HTTPS controller and read-only account. `DNAC_VERIFY_SSL=false` is permitted only for private VPN/lab IPs (e.g. `https://10.10.20.85`). |

## Operations and testing

```powershell
python -m intellinet.ops validate
python -m intellinet.ops health database
python -m intellinet.ops health engine
python -m intellinet.ops health simulator
python -m intellinet.ops health dashboard
python -m intellinet.ops metrics
python -m pytest -q tests
python tests/service_smoke.py
```

Health commands check the separate services. The dashboard probe expects port 8501 and verifies dependencies. A stale or degraded engine heartbeat fails the check. The embedded UI displays its own in-process status. The smoke test needs free loopback port 8501, launches temporary services and drives Streamlit AppTest. It stops its own processes. See [validation details](GAP_REPORT.md) for the checks actually run.

JSON engine logs include a cycle ID, correlation ID and applicable incident ID. Metrics aggregate closed-loop tickets only. Detection measures known injection to detection, diagnosis measures detection to diagnosis, remediation measures diagnosis or approval to post-change baseline, and MTTR averages detection to closure for resolved tickets. Unattended resolution and escalation divide by closed tickets. Approval divides approved requests by all requests. Rollback divides recorded rollback outcomes by completed verification attempts. Missing samples are null. Virtual time can yield zero processing latency. No hardware throughput or latency inference follows.

## Optional connections

- **MCP and Discord** — With the service database and settings, use `python -m intellinet.mcp_server` for stdio or `python -m intellinet.discord_bot` for an explicitly configured bot. MCP write requests must match an engine plan. Requested rollback goes through due verification. Historical outbox rows can be delivered when a sender starts. Isolate demo storage from real recipients.
- **Owned lab** — Review [inventory](lab/inventory.json) and [Containerlab topology](lab/containerlab.clab.yml). Supply licensed compatible images, check actual interfaces, host keys, flash support, privileges and policy definitions. Set `TARGET_MODE=lab`, `DASHBOARD_RUNTIME=service`, a separate DB, credentials, `ENGINE_MODE=baseline` and an empty write list. Validate first. Only after explicit authorization, review a read-only polling cycle. The SSH driver approximates overall health and uses placeholder memory data. The fault helper requires an allowlisted device and explicit confirmation. No lab commands were run here.
- **Cisco Catalyst / DNA Center (including DevNet VPN Sandbox)** — Set `TARGET_MODE=dnac`, `DASHBOARD_RUNTIME=service`, a separate `DB_PATH` (e.g. `catalyst_live.db`), `HTTPS` URL, credentials, and an empty `WRITE_ALLOWLIST=`. For the DevNet Catalyst Center Reservable Sandbox over AnyConnect VPN (`https://10.10.20.85`, self-signed certificate; switch inventory in [lab/catalyst_sandbox_inventory.json](lab/catalyst_sandbox_inventory.json)), set `DNAC_VERIFY_SSL=false`. Run `python -m intellinet.lab_faults probe-dnac` for a quick read-only check, or `python -m intellinet.lab_faults capture-dnac --db catalyst_live.db` to poll real inventory, health, topology and Command Runner outputs into a standalone SQLite database that can also be viewed offline in the dashboard when the VPN is disconnected.

## Scope of the evaluation

The benchmark runs 12 predefined cases per mode against independent virtual networks. Baseline uses overall health at or below 30 or loss of reachability. Its manual closure delay is **assumed at 480 s**. Closed loop uses two polls and a **scripted 15 s approval delay**. Baseline has scenario context to label detected events. Accuracy is measured only for detected trials. The historical CSV field `auto_resolved` includes approved automation. Use `outcome=AUTO_RESOLVED` for unattended repairs. Unresolved and missed trials have no MTTR. A faster average across different resolved subsets does not establish a causal performance gain.

Real deployment still needs individual identity and access control, secret management, encrypted storage, audit retention and integrity, backup file verification on the actual platform, reliable incident recovery, telemetry freshness guarantees and coordinated change ownership. Keep the prototype isolated. It is unsuitable for unattended production writes.

## Authors

- **Tarang Patra** ([Tarang2005](https://github.com/Tarang2005))
- **Pranav K Roy** ([ReitardXd](https://github.com/ReitardXd))
- **Karthik Saravanamuthu** ([skarthik2k5](https://github.com/skarthik2k5))

## License

Licensed under the [GNU General Public License v3.0](LICENSE).
