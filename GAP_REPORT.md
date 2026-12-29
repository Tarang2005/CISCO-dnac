# Intelli-Net gap report

## Assessment before edits

Inspected all 11 slides including the architecture diagram on slide 8, the seven objectives on slide 9, README, Agent.md, both generations of Python code, tests, configuration, inventory, lab topology, sample data formats, benchmark CSVs and SQLite schemas. The workspace is a directory without Git metadata. No credentials, lab devices or external messaging services were used. The original databases and sample files are outside the test workflow.

Baseline on Windows, Python 3.13.14, with outbound integrations disabled and pytest cache and bytecode writes disabled. `python -m pytest -q tests` returned **22 passed, 1 warning in 44.87s**. Starlette uses a deprecated AnyIO alias. Initial focused Flake8 checks found two unused locals and one unused import.

| Objective or requirement | Existing evidence | Gap and consequence |
|---|---|---|
| Detect four classes | Windowed detector, CLI parser, topology suppression and virtual clock tests | Missing CPU defaults to zero, missing counters appear clean, equal timestamps duplicate devices, flood injection time can be lost. Persistent escalations can re-open repeatedly. |
| Evidence and diagnosis | Ten rule categories and optional structured chat | Slide 8 labels Groq. The package actually uses compatible chat or rules. No evidence of model accuracy in deployment. Local validation permits extra fields, mismatched causes and retargeted interfaces. |
| Allowlisted remediation and backup | Fixed templates and device allowlist | Direct tools can omit context, reuse unrelated backups or change parameters. Newlines are normalized before checking. Driver read filters are broader than MCP. The interface risk defaults to access if topology is absent. |
| Verification, rollback and escalation | Success and persistent overload tested | Post-change exceptions can strand a ticket. A mismatch can be reported as successful rollback. Configuration rollback cannot reverse physical conditions or all runtime state. |
| Risk approval | Dashboard buttons, Discord and SQLite | Empty Discord list permits everyone. Expiry checked after approval. Baseline can advance closed-loop tickets. Showcase approves unrelated requests. UI always runs a different simulator, even under lab settings. |
| Three validation environments | Stateful five-switch model, lab inventory, fake SSH and read-only HTTP tests | README language about exact API equivalence and three-stage validation overstates the evidence. Simulator jitter varies by process. No physical hardware or live controller validation. |
| Comparative evaluation | 12 scenarios per mode | Baseline manual delay is assumed, diagnosis has scenario context, approvals are scripted, and MTTR excludes misses. Approved fixes count as automation. UI hardcodes rollback success and uses text matching. |
| Operational readiness | SQLite WAL, outbox and audit records | No health probes, structured logs, metrics command, deployment bundle, startup validator or shutdown handling. Request bodies, exceptions, backup contents and webhook URLs could disclose secrets. TLS verification defaults off. |
| Panel workflow | Four dashboard tabs and an injector | No clear separation of simulated and connected operation, no reliable approval identity/history or explicit failure timeline. Demo reset deletes history. Legacy scripts operate on a separate database and JSON, and cannot demonstrate verified recovery. |

The appropriate scope is a single-engine academic prototype. Keep the existing simulation, restrict changes at each entry point, separate connected and embedded runs, and report denominators and assumptions. Real-world effectiveness, autonomous production safety and model quality require independent work.

## Final disposition

| Area | Completed in this repository | Remaining work or qualification |
|---|---|---|
| Safety and correctness | Exact read filters, strict parameters, bounded simulator inputs, database scoping, one device change at a time, proposal and expiry checks, role and uplink promotion, denial on empty Discord list, pre-write copy confirmation, metadata-only backups, fresh verification, restoration outcomes, audit and repeat-fault holds | A trusted local administrator can change the database or code. Flash copy confirmation relies on recognized CLI output. A hash of running-config does not independently prove flash durability. Lab-specific parsing and fault recovery need validation. |
| Diagnosis | Separate structured adapter, existing schema, cause/target validation, recommendation mapping, low-confidence escalation, timeout fallback and deterministic rules | LLM internals, real provider quality, evidence entailment and testing on unfamiliar cases remain with the model team. No new model was built. |
| Operations | Configuration validator, JSON engine logs with correlation IDs, service and DB probes, aggregated rates and latency, stop signals, bounded retries and timeouts | Single engine and SQLite. No high availability, end-to-end transaction across network and DB, automatic crash reconciliation, retention policy or guaranteed exactly-once Discord delivery. |
| Deployment | Non-root image definition, explicit build context, Compose simulation, private simulator, loopback dashboard, SQLite volume and one-shot initialization, temporary local demo | Dockerfile parsed and Compose validated. Image build and container behavior remain unverified because the Docker Linux engine was unavailable. |
| Dashboard and demo | Embedded simulator and service view, live incident table, reason and evidence, per-incident audit timeline, approver, hash, rollback outcome, comparison, failure and rejection tests | Embedded time advances with actions. Simulated flash and device state are memory-only. Previous incidents are history after restart. Dashboard approvals use role identity. Use Discord user IDs for individual attribution. |
| Documentation | README, panel script and FAQ, LLM contract, gap analysis and commands | The reference presentation was left unchanged. Slide 8 depicts a conceptual external model. The tested demo uses rules. |

### What is simulated

- Five virtual switches, CLI responses, controller tasks, packet and drop rates, faulty links, flash files, policies, verification observations and fault recurrence. Fixed clock inputs give deterministic behavior. Service timing varies.
- The four-ticket showcase scripts one decision after 12 virtual seconds. Interactive dashboard clicks are separate. The benchmark assumes 15 seconds for approval and 480 seconds for manual closure. The monitoring baseline does not actually employ a human or perform a repair.
- A fake Netmiko session stands in for SSH. Mock HTTP transports cover Discord and retry behavior. Local HTTP services were exercised on loopback. This does not validate an external controller, real Discord channel or physical switch.

### What needs authorized access

Verify license and topology, host keys, controller identity to SSH inventory mapping, interface names, missing and stale data behavior, controller API and task responses, policy installation, flash capacity, copy and replace prompts, exact rollback hashes and out-of-band recovery on an owned lab. Establish a maintenance window, change owner and recovery plan before any writes. Measure false positives, diagnosis quality and real manual resolution times independently. A successful scripted trial does not answer those questions.

## Validation ledger

All original tests were retained. Each full run used the following PowerShell environment to isolate the suite and avoid external messaging, dotenv reads and cache changes.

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

| Checkpoint | Result for the full command | Findings and corrections |
|---|---|---|
| Before edits | 22 passed in 44.87 s | Baseline reproduced. |
| Phase 1 | 32 passed in 48.53 s | Scope, backups, refusal, expiry, rollback error and LLM boundary coverage. |
| Phase 2 | 12 failed, 36 passed in 44.87 s, then 48 passed in 51.16 s | An HTTP client default-auth object was incompatible with the test client. Omitting the optional argument fixed it. |
| Phase 3 | 50 passed in 51.45 s | Added deployment and isolated launcher checks. |
| Phase 4 | 3 failed, 50 passed in 75.25 s, then 54 passed in 65.44 s | Streamlit recreated runtime classes on rerun. Moving them into a module fixed the cached type checks. A follow-up test verifies an unconfirmed restore displays as 0/1. |
| Phase 5 | 55 passed in 66.24 s, then **57 passed, 1 warning in 51.59 s** | Checked explicitly empty write list, panel evidence, model fallback and webhook exception redaction. |

Every full run reported the same Starlette TestClient deprecation warning about the AnyIO BlockingPortal alias.

### Commands for review

```powershell
python -m intellinet.ops validate
python -m intellinet.demo --check
python tests/service_smoke.py
python -m flake8 intellinet dashboard.py tests --select=E9,F63,F7,F82,F401,F841
python -m mypy --cache-dir="$env:TEMP\intellinet-mypy" --ignore-missing-imports --follow-imports=silent intellinet dashboard.py
docker compose config --quiet
docker compose config --services
docker build --check .
```

- Configuration validation returned valid, sim, closed_loop. The clean launcher command exited 0. Its console filter was `python -m intellinet.demo --check 2>&1 | Where-Object { $_ -notmatch '"level": "INFO"' }`. It created its own temporary database and CSV directory. Use `python -m intellinet.demo` for the interactive variant.
- The service smoke test initially exposed the cached runtime problem above. After the fix, all four dependency checks passed. A real local HTTP simulator and engine processed an approved uplink and a sustained overload. Streamlit AppTest drove the buttons. The Streamlit server process also responded to its health probe. The test terminates its own subprocesses.
- Focused Flake8 started with three findings. Initial mypy with `--cache-dir=nul` reported 60 errors in 13 files. The final type check uses a cache outside the project and excludes missing third-party stubs. Final focused Flake8 exited 0 without findings. Final mypy exited 0 with no issues in 34 source files. These checks cover the selected rules and modules only.
- Compose v5.1.4 returned exit 0 and listed database, simulator, engine and dashboard. Docker build check returned exit 1 because the Docker Desktop Linux named pipe was unavailable. An independent parser accepted 12 instructions using the following PowerShell commands. This check does not pull the base image or install container dependencies.

```powershell
$checker = Join-Path $env:TEMP "intellinet-docker-check"
python -m pip install --disable-pip-version-check --only-binary=:all: --target $checker dockerfile --quiet --retries 1 --timeout 5
$env:PYTHONPATH = $checker
python -c "import dockerfile; print([c.cmd for c in dockerfile.parse_file('Dockerfile')])"
```

### Recorded simulation evidence

The clean run `a38b63f1` used a new temporary directory named `intellinet-c8uap26p`. The path and run ID change on every launch. The demo verified four tickets and 24 evaluation rows. The database stayed separate from both repository databases.

| Experiment | Detection | Mean detection for detected cases | Resolved | Mean detection-to-resolution for resolved cases |
|---|---:|---:|---|---:|
| Monitoring-only benchmark | 3/12 | 7.5 s | 3 assumed manual closures | 480 s assumed |
| Closed-loop benchmark | 12/12 | 22.5 s | 4 unattended and 4 approved | 27.5 virtual s |
| Four concurrent showcase faults | 4/4 | 30 s | 2 unattended and 1 scripted approval | 34 virtual s |

Two benchmark remediations failed verification. Both restored the expected configuration hash and escalated. Two other cases needed manual action without a change. Diagnosis labels matched the detected test cases under rules. That result describes the supplied catalog only. The dashboard rendered **2 / 2** verified rollback trials on this database.

For the four-ticket showcase, `python -m intellinet.ops health database` returned true and `python -m intellinet.ops metrics` reported 50% unattended resolution, 100% approval (one request), 25% rollback, 25% escalation and one failed verification. Diagnosis and remediation each consumed zero virtual seconds because processing does not advance the test clock. The four-ticket run polls at different times from the benchmark. Comparing their MTTR values as performance measurements would be misleading.
