import json
import sqlite3
from datetime import datetime

# ─── CONFIG ───────────────────────────────────────────────────────────────────
DB_PATH          = "incidents.db"
DEVICE_JSON_PATH = "device_health.json"

# Which device to break and what kind of failure
FAILURE_SCENARIOS = {
    "1": {
        "label": "Device Unreachable (sw1 goes offline)",
        "device": "sw1",
        "changes": {
            "reachabilityHealth": "UNREACHABLE",
            "overallHealth": 0,
            "cpuHealth": 0,
            "memoryUtilizationHealth": 0.0,
        }
    },
    "2": {
        "label": "High CPU on sw2 (CPU spike to 95%)",
        "device": "sw2",
        "changes": {
            "cpuUtilization": 95.0,
            "cpuUlitilization": 95.0,
            "cpuHealth": 5,
            "overallHealth": 10,
        }
    },
    "3": {
        "label": "Interface link errors on sw3",
        "device": "sw3",
        "changes": {
            "interfaceLinkErrHealth": 0,
            "overallHealth": 10,
        }
    },
    "4": {
        "label": "High memory on sw4 (Memory at 92%)",
        "device": "sw4",
        "changes": {
            "memoryUtilization": 92,
            "memoryUtilizationHealth": 5.0,
            "overallHealth": 10,
        }
    },
}

# ─── DB SETUP ─────────────────────────────────────────────────────────────────
def init_db():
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

def open_ticket(device_name, ip_address, raw_error_log):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    now = datetime.utcnow().isoformat(sep=" ", timespec="seconds")
    c.execute("""
        INSERT INTO incidents (device_name, ip_address, status, raw_error_log, created_at)
        VALUES (?, ?, 'OPEN', ?, ?)
    """, (device_name, ip_address, json.dumps(raw_error_log, indent=2), now))
    ticket_id = c.lastrowid
    conn.commit()
    conn.close()
    return ticket_id, now

# ─── MAIN ─────────────────────────────────────────────────────────────────────
def main():
    print("\n" + "="*55)
    print("  FAILURE SIMULATOR")
    print("="*55)
    print("\nPick a failure scenario:\n")
    for key, scenario in FAILURE_SCENARIOS.items():
        print(f"  [{key}] {scenario['label']}")
    print()

    choice = input("Enter choice (1-4): ").strip()
    if choice not in FAILURE_SCENARIOS:
        print("Invalid choice. Exiting.")
        return

    scenario = FAILURE_SCENARIOS[choice]
    target_device = scenario["device"]

    # Load the real JSON
    with open(DEVICE_JSON_PATH, "r") as f:
        data = json.load(f)

    devices = data["response"]

    # Find the target device and inject failure
    target = next((d for d in devices if d["name"] == target_device), None)
    if not target:
        print(f"Device {target_device} not found in JSON.")
        return

    print(f"\n🔧 Injecting failure: {scenario['label']}")
    print(f"\nBefore:")
    for key in scenario["changes"]:
        print(f"  {key}: {target.get(key)}")

    # Apply the failure
    for key, val in scenario["changes"].items():
        target[key] = val

    print(f"\nAfter:")
    for key in scenario["changes"]:
        print(f"  {key}: {target.get(key)}")

    # Build the raw error log (what gets stored in DB + sent to GenAI)
    raw_error_log = {
        "device_name":           target["name"],
        "ip_address":            target["ipAddress"],
        "overallHealth":         target["overallHealth"],
        "reachabilityHealth":    target["reachabilityHealth"],
        "cpuUtilization":        target["cpuUtilization"],
        "memoryUtilization":     target["memoryUtilization"],
        "interfaceLinkErrHealth":target["interfaceLinkErrHealth"],
        "cpuHealth":             target["cpuHealth"],
        "memoryUtilizationHealth":target["memoryUtilizationHealth"],
        "osVersion":             target["osVersion"],
        "model":                 target["model"],
        "timestamp":             datetime.utcnow().isoformat()
    }

    # Save ticket to DB
    init_db()
    ticket_id, created_at = open_ticket(
        target["name"],
        target["ipAddress"],
        raw_error_log
    )

    print(f"\n{'='*55}")
    print(f"  🎫 TICKET CREATED")
    print(f"{'='*55}")
    print(f"  Ticket ID  : #{ticket_id}")
    print(f"  Device     : {target['name']} ({target['ipAddress']})")
    print(f"  Created At : {created_at}")
    print(f"  Status     : OPEN")
    print(f"\n  Raw error log saved to incidents.db")
    print(f"{'='*55}\n")

    # Save modified JSON for inspection
    with open("device_health_simulated.json", "w") as f:
        json.dump(data, f, indent=4)
    print(f"  Modified device data saved → device_health_simulated.json")
    print(f"\n  ✅ Ready for GenAI + Webhook stages!\n")

if __name__ == "__main__":
    main()
