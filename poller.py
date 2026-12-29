import requests
import json
import sqlite3
import time
import logging
import os
from datetime import datetime
from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth
from requests.packages.urllib3.exceptions import InsecureRequestWarning

# Suppress SSL warnings for sandbox
requests.packages.urllib3.disable_warnings(InsecureRequestWarning)

# ─── CONFIG ───────────────────────────────────────────────────────────────────
load_dotenv()
BASE_URL   = os.getenv("DNAC_BASE_URL", "")
USERNAME   = os.getenv("DNAC_USERNAME", "")
PASSWORD   = os.getenv("DNAC_PASSWORD", "")
POLL_INTERVAL = 300          # seconds (5 minutes)
HEALTH_THRESHOLD = 30        # devices at or below this score trigger a ticket
DB_PATH    = "incidents.db"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("poller.log"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger(__name__)

# ─── DATABASE SETUP ───────────────────────────────────────────────────────────
def init_db():
    """Create the Incidents table if it doesn't exist."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS incidents (
            ticket_id       INTEGER PRIMARY KEY AUTOINCREMENT,
            device_name     TEXT    NOT NULL,
            ip_address      TEXT    NOT NULL,
            status          TEXT    NOT NULL DEFAULT 'OPEN',
            raw_error_log   TEXT,
            ai_root_cause   TEXT,
            created_at      TIMESTAMP NOT NULL,
            resolved_at     TIMESTAMP,
            mttr_minutes    REAL
        )
    """)
    conn.commit()
    conn.close()
    log.info("Database initialised at %s", DB_PATH)

# ─── DATABASE HELPERS ─────────────────────────────────────────────────────────
def get_open_ticket(device_name: str):
    """Return the open ticket for a device, or None."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute(
        "SELECT ticket_id, created_at FROM incidents WHERE device_name=? AND status='OPEN'",
        (device_name,)
    )
    row = c.fetchone()
    conn.close()
    return row  # (ticket_id, created_at) or None

def open_ticket(device_name: str, ip_address: str, raw_error_log: dict) -> int:
    """Insert a new OPEN incident and return its ticket_id."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    now = datetime.utcnow().isoformat(sep=" ", timespec="seconds")
    c.execute("""
        INSERT INTO incidents (device_name, ip_address, status, raw_error_log, created_at)
        VALUES (?, ?, 'OPEN', ?, ?)
    """, (device_name, ip_address, json.dumps(raw_error_log), now))
    ticket_id = c.lastrowid
    conn.commit()
    conn.close()
    log.warning("🎫 TICKET OPENED  | #%d | %s (%s)", ticket_id, device_name, ip_address)
    return ticket_id

def resolve_ticket(ticket_id: int, created_at_str: str):
    """Mark a ticket RESOLVED and compute MTTR."""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    now = datetime.utcnow()
    resolved_at = now.isoformat(sep=" ", timespec="seconds")

    created_at = datetime.fromisoformat(created_at_str)
    mttr = round((now - created_at).total_seconds() / 60, 2)

    c.execute("""
        UPDATE incidents
        SET status='RESOLVED', resolved_at=?, mttr_minutes=?
        WHERE ticket_id=?
    """, (resolved_at, mttr, ticket_id))
    conn.commit()
    conn.close()
    log.info("✅ TICKET RESOLVED | #%d | MTTR: %.1f min", ticket_id, mttr)
    return mttr

# ─── DNAC AUTH ────────────────────────────────────────────────────────────────
def get_token() -> str:
    """Authenticate and return a fresh X-Auth-Token."""
    resp = requests.post(
        f"{BASE_URL}/dna/system/api/v1/auth/token",
        auth=HTTPBasicAuth(USERNAME, PASSWORD),
        verify=True,
        timeout=15
    )
    resp.raise_for_status()
    token = resp.json()["Token"]
    log.info("🔑 Auth token refreshed")
    return token

# ─── TELEMETRY FETCH ──────────────────────────────────────────────────────────
def fetch_device_health(headers: dict) -> list:
    """Return list of device health objects from DNAC."""
    resp = requests.get(
        f"{BASE_URL}/dna/intent/api/v1/device-health",
        headers=headers,
        verify=True,
        timeout=15
    )
    resp.raise_for_status()
    return resp.json().get("response", [])

# ─── STATE COMPARISON ENGINE ──────────────────────────────────────────────────
def compare_and_act(devices: list, previous_state: dict) -> dict:
    """
    Compare current device health against previous state.
    Opens tickets for newly degraded devices.
    Resolves tickets for recovered devices.
    Returns updated state snapshot.
    """
    current_state = {}

    for device in devices:
        name          = device.get("name", "unknown")
        ip            = device.get("ipAddress", "0.0.0.0")
        health        = device.get("overallHealth", -1)
        reachability  = device.get("reachabilityHealth", "UNKNOWN")

        # A device is "unhealthy" if health score is low OR unreachable
        is_unhealthy = (health != -1 and health <= HEALTH_THRESHOLD) or \
                       (reachability not in ("REACHABLE", ""))

        current_state[name] = {
            "ip": ip,
            "health": health,
            "reachability": reachability,
            "unhealthy": is_unhealthy
        }

        was_unhealthy = previous_state.get(name, {}).get("unhealthy", False)
        open_ticket_row = get_open_ticket(name)

        if is_unhealthy and not was_unhealthy:
            # ── New failure detected ──
            raw_log = {
                "device_name": name,
                "ip_address": ip,
                "overallHealth": health,
                "reachabilityHealth": reachability,
                "cpuUtilization": device.get("cpuUtilization"),
                "memoryUtilization": device.get("memoryUtilization"),
                "interfaceLinkErrHealth": device.get("interfaceLinkErrHealth"),
                "timestamp": datetime.utcnow().isoformat()
            }
            open_ticket(name, ip, raw_log)

        elif not is_unhealthy and was_unhealthy and open_ticket_row:
            # ── Device recovered ──
            ticket_id, created_at = open_ticket_row
            resolve_ticket(ticket_id, created_at)

        else:
            status = "🔴 DEGRADED (open ticket)" if is_unhealthy else "🟢 HEALTHY"
            log.info("%-6s | Health: %3s | %-9s | %s",
                     name, health, reachability, status)

    return current_state

# ─── MAIN LOOP ────────────────────────────────────────────────────────────────
def main():
    init_db()
    previous_state: dict = {}
    token_refresh_interval = 3600  # re-auth every hour
    last_auth = 0

    log.info("🚀 Poller started — polling every %ds | threshold ≤ %d",
             POLL_INTERVAL, HEALTH_THRESHOLD)

    while True:
        try:
            # Refresh token if needed
            if time.time() - last_auth > token_refresh_interval:
                token = get_token()
                headers = {"X-Auth-Token": token, "Content-Type": "application/json"}
                last_auth = time.time()

            log.info("─" * 55)
            log.info("📡 Polling device health …")
            devices = fetch_device_health(headers)
            log.info("   %d device(s) returned", len(devices))

            previous_state = compare_and_act(devices, previous_state)

        except requests.exceptions.ConnectionError:
            log.error("❌ Cannot reach DNAC — will retry in %ds", POLL_INTERVAL)
        except requests.exceptions.HTTPError as e:
            log.error("HTTP error: %s", type(e).__name__)
            last_auth = 0   # force re-auth on next cycle
        except Exception as e:
            log.error("Unexpected error: %s", type(e).__name__)

        time.sleep(POLL_INTERVAL)

if __name__ == "__main__":
    main()
