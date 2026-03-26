import json
import sqlite3
from datetime import datetime

# ─── CONFIG ───────────────────────────────────────────────────────────────────
DB_PATH          = "incidents.db"
DEVICE_JSON_PATH = "device_health.json"

# Healthy baseline values to restore the device to
HEALTHY_BASELINE = {
    "reachabilityHealth": "REACHABLE",
    "overallHealth": 100,
    "cpuUtilization": 26.0,
    "cpuUlitilization": 26.0, # Catching that typo in your config
    "cpuHealth": 100,
    "memoryUtilization": 67.0,
    "memoryUtilizationHealth": 100,
    "interfaceLinkErrHealth": 10
}

def get_open_tickets():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row # Allows accessing columns by name
    c = conn.cursor()
    c.execute("SELECT * FROM incidents WHERE status = 'OPEN'")
    tickets = c.fetchall()
    conn.close()
    return tickets

def resolve_ticket_in_db(ticket_id, created_at_str):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    
    # Calculate MTTR
    now = datetime.utcnow()
    now_str = now.isoformat(sep=" ", timespec="seconds")
    
    # Convert DB timestamp string back to object for math
    created_at = datetime.fromisoformat(created_at_str)
    duration = now - created_at
    mttr_minutes = round(duration.total_seconds() / 60, 2)

    c.execute("""
        UPDATE incidents 
        SET status = 'RESOLVED', 
            resolved_at = ?, 
            mttr_minutes = ? 
        WHERE ticket_id = ?
    """, (now_str, mttr_minutes, ticket_id))
    
    conn.commit()
    conn.close()
    return now_str, mttr_minutes

def heal_device_json(device_name):
    with open(DEVICE_JSON_PATH, "r") as f:
        data = json.load(f)

    # Find the device and reset its values
    for device in data["response"]:
        if device["name"] == device_name:
            print(f"🩹 Healing {device_name} in JSON...")
            for key, val in HEALTHY_BASELINE.items():
                if key in device:
                    device[key] = val
            break

    with open(DEVICE_JSON_PATH, "w") as f:
        json.dump(data, f, indent=4)

# ─── MAIN ─────────────────────────────────────────────────────────────────────
def main():
    print("\n" + "="*55)
    print("  S.I.C.R.O. INCIDENT RESOLVER")
    print("="*55)

    tickets = get_open_tickets()

    if not tickets:
        print("\n ✅ No open incidents found. The network is healthy!")
        return

    print(f"\nFound {len(tickets)} Open Incident(s):")
    for t in tickets:
        print(f"  [#{t['ticket_id']}] Device: {t['device_name']} | Created: {t['created_at']}")

    choice = input("\nEnter Ticket ID to resolve (or 'all'): ").strip()

    tickets_to_resolve = []
    if choice.lower() == 'all':
        tickets_to_resolve = tickets
    else:
        target = next((t for t in tickets if str(t['ticket_id']) == choice), None)
        if target:
            tickets_to_resolve = [target]
        else:
            print("Invalid Ticket ID.")
            return

    for t in tickets_to_resolve:
        # 1. Update DB
        res_at, mttr = resolve_ticket_in_db(t['ticket_id'], t['created_at'])
        
        # 2. Heal the JSON so the Dashboard spike goes away
        heal_device_json(t['device_name'])

        print(f"\n{'='*55}")
        print(f"  ✅ TICKET RESOLVED")
        print(f"{'='*55}")
        print(f"  Ticket ID  : #{t['ticket_id']}")
        print(f"  Device     : {t['device_name']}")
        print(f"  Resolved At: {res_at}")
        print(f"  MTTR       : {mttr} Minutes")
        print(f"{'='*55}")

    print(f"\n  ✅ Dashboard telemetry will now return to baseline.\n")

if __name__ == "__main__":
    main()