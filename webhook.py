import sqlite3
import requests
import json
import os
from dotenv import load_dotenv

load_dotenv()
# Discord Webhook URL comes from .env (never hardcode it)
WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "")

def send_alert():
    conn = sqlite3.connect('incidents.db')
    cursor = conn.cursor()
    
    # Get the latest ticket that has an AI explanation
    # Using ORDER BY ticket_id DESC to ensure we get the newest one first
    cursor.execute("""
        SELECT ticket_id, device_name, ip_address, ai_root_cause 
        FROM incidents 
        WHERE ai_root_cause IS NOT NULL 
        ORDER BY ticket_id DESC 
        LIMIT 1
    """)
    ticket = cursor.fetchone()
    conn.close()

    if not ticket:
        print("No analyzed tickets found to send. (Make sure to run genai.py first!)")
        return

    tid, device, ip, cause = ticket
    
    # DISCORD FIX: Change "text" to "content"
    payload = {
        "content": (
            f"🚨 **NETWORK ALERT: Ticket #{tid}**\n"
            f"**Device:** {device} ({ip})\n"
            f"**Status:** OPEN\n\n"
            f"**AI Analysis:**\n{cause}"
        )
    }

    try:
        response = requests.post(WEBHOOK_URL, json=payload, timeout=10)
    except requests.RequestException:
        print("Webhook unavailable. Check the private configuration and connectivity.")
        return
    if response.status_code in [200, 204]:
        print(f"✅ Alert for Ticket #{tid} sent successfully to Discord!")
    else:
        print(f"❌ Failed to send alert: {response.status_code}")

if __name__ == "__main__":
    send_alert()