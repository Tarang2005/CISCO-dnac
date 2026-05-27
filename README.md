# NERVE (Network Event Response & Vigilance Engine)
### Self-healing Incident Command & Response Orchestrator

An automated network incident response pipeline built on **Cisco DNA Center (DNAC)** APIs, **Groq LLaMA 3.1**, **Discord webhooks**, **SQLite**, and **Streamlit**. Detects network anomalies, performs AI-driven root cause analysis, broadcasts alerts, and applies remediation — all in a single orchestrated pipeline.

---

## What It Does

When a network device triggers an anomaly (CPU spike, unreachability, traffic congestion), S.I.C.R.O. runs a four-stage pipeline:

```
[DETECTION] → [AI ANALYSIS] → [ALERT BROADCAST] → [REMEDIATION]
```

1. **Detection** — Injects or polls a failure event, opens a ticket in `incidents.db`, and writes updated telemetry to `device_health_simulated.json`
2. **AI Analysis** — Feeds raw device telemetry to LLaMA 3.1 (via Groq) to produce a plain-English root cause analysis, severity rating, and fix recommendations, then saves the output back to the DB
3. **Alert Broadcast** — Posts the incident summary to a Discord channel via webhook
4. **Remediation** — Marks tickets resolved, calculates MTTR, and flips the dashboard from RED → GREEN

A **Streamlit dashboard** (`dashboard.py`) provides a live view of device health and incident status throughout.

---

## Architecture

```
Cisco DNAC API
     │
     ▼
dnac.py ──────────── fetches live telemetry → *.json files
     │
     ▼
simulate_failure.py ─ injects anomaly → incidents.db (OPEN ticket)
     │
     ▼
genai.py ──────────── Groq LLaMA 3.1 RCA → incidents.db (ai_root_cause)
     │
     ▼
webhook.py ─────────── Discord alert
     │
     ▼
manual_resolver.py ─── closes ticket, logs MTTR → incidents.db (RESOLVED)

dashboard.py ────────── Streamlit UI (reads device_health_simulated.json + incidents.db)
engine.py ───────────── orchestrates all stages automatically
```

---

## Project Structure

| File | Description |
|---|---|
| `dnac.py` | Authenticates to Cisco DNAC and pulls network/device/client health into local JSON files |
| `simulate_failure.py` | Injects one of 4 pre-defined failure scenarios into device data and creates an incident ticket |
| `genai.py` | Runs LLaMA 3.1-8b (Groq) on the raw telemetry of the latest unanalyzed ticket |
| `webhook.py` | Posts the AI analysis to a Discord channel via webhook |
| `manual_resolver.py` | Resolves open tickets and computes MTTR |
| `dashboard.py` | Streamlit dashboard showing live CPU telemetry and incident status |
| `engine.py` | Autonomous pipeline — runs all stages sequentially with a single command |
| `poller.py` | Polls DNAC periodically for updated health data |
| `resetdb.py` | Wipes `incidents.db` back to a clean state |
| `view_tickets.py` | Prints all tickets from `incidents.db` to stdout |
| `incidents.db` | SQLite database storing all incident tickets |
| `*.json` | Cached DNAC telemetry snapshots (network, device, client health, issues) |

---

## Failure Scenarios

| # | Label | Device | Simulated Condition |
|---|---|---|---|
| 1 | Total Network Drop | sw1 | Unreachable, health = 0 |
| 2 | CPU Spike | sw2 | CPU at 95%, health = 5 |
| 3 | Process Loop | sw3 | CPU at 88%, health = 15 |
| 4 | Traffic Congestion | sw4 | CPU at 92%, health = 8 |

---

## Setup

### Prerequisites

- Python 3.10+
- A [Groq API key](https://console.groq.com/) (free tier works)
- A Discord server with a webhook URL
- Access to a Cisco DNAC sandbox (e.g., [Cisco DevNet Sandbox](https://developer.cisco.com/site/sandbox/))

### Install dependencies

```bash
pip install streamlit openai python-dotenv requests
```

### Configure credentials

Create a `.env` file in the project root:

```env
GROQ_API_KEY=your_groq_key_here
DISCORD_WEBHOOK_URL=your_webhook_url_here
```

> **Note:** `dnac.py` currently has the sandbox credentials hardcoded. Replace `BASE_URL`, `USERNAME`, and `PASSWORD` with your own DNAC instance values if not using the default DevNet sandbox.

---

## Running

### Option A — Automated (recommended)

Runs all four pipeline stages in sequence:

```bash
# Terminal 1: start the dashboard
streamlit run dashboard.py

# Terminal 2: run the full pipeline
python engine.py
```

`engine.py` will pause before the remediation stage and prompt you to press Enter, giving you a chance to observe the RED state on the dashboard first.

### Option B — Manual (step by step)

```bash
# 1. Start dashboard
streamlit run dashboard.py

# 2. Inject a failure (pick scenario 1–4)
python simulate_failure.py

# (optional) inspect tickets
python view_tickets.py

# 3. Run AI analysis
python genai.py

# 4. Broadcast to Discord
python webhook.py

# 5. Resolve the incident
python manual_resolver.py
```

### Utilities

```bash
# Reset the database
python resetdb.py

# Poll DNAC for fresh health data
python poller.py
```

---

## Tech Stack

- **Cisco DNA Center** — network telemetry via REST API (`/dna/intent/api/v1/`)
- **Groq + LLaMA 3.1 8B Instant** — ultra-low-latency AI inference for root cause analysis
- **SQLite** — lightweight incident ticketing with MTTR tracking
- **Streamlit** — real-time network health dashboard
- **Discord Webhooks** — instant alert delivery
- **Python** — orchestration, simulation, and glue

---

## Authors

- [Tarang2005](https://github.com/Tarang2005)
- [ReitardXd](https://github.com/ReitardXd)
- [skarthik2k5](https://github.com/skarthik2k5)

---

## License

This project was built as a minor academic project at SRMIST. No license is currently specified — contact the authors before reuse.
