import json
import os
import sqlite3  # Added this to talk to your database
from openai import OpenAI
from intellinet.validation import redact
from dotenv import load_dotenv

# ─── CONFIG ───────────────────────────────────────────────────────────────────
load_dotenv()

# Initialize the client to use Groq's ultra-fast LPU network
client = OpenAI(
    api_key=os.getenv("GROQ_API_KEY", ""),  # secret lives in .env only
    base_url="https://api.groq.com/openai/v1" 
)

# ─── PROMPT BUILDER ───────────────────────────────────────────────────────────
def build_prompt(raw_error_log: dict) -> str:
    return f"""
You are a senior network engineer analyzing a network device alert.
A device in our enterprise network has triggered an incident ticket.

Here is the raw telemetry data collected from the device:

{json.dumps(raw_error_log, indent=2)}

Based on this data, provide:

1. WHAT HAPPENED - explain the issue in plain English (1-2 sentences, no jargon)
2. LIKELY CAUSE - what probably caused this (1-2 sentences)
3. SEVERITY - one word: Critical / High / Medium / Low
4. SUGGESTED FIX - specific steps a network engineer should take (2-3 bullet points)

Keep it concise and actionable. Do not use markdown, just plain text with the labels above.
""".strip()

# ─── MAIN ANALYSIS LOGIC ──────────────────────────────────────────────────────
def analyze_ticket(raw_error_log: dict) -> str:
    prompt = build_prompt(raw_error_log)
    
    try:
        response = client.chat.completions.create(
            model="llama-3.1-8b-instant", 
            messages=[
                {"role": "system", "content": "You are a precise and analytical network engineering AI."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.1, 
            max_tokens=300   
        )
        
        explanation = response.choices[0].message.content.strip()
        return redact(explanation)

    except Exception as e:
        return f"Error processing telemetry: {type(e).__name__}"

# ─── DATABASE EXECUTION ───────────────────────────────────────────────────────
if __name__ == "__main__":
    # 1. Connect to your database
    conn = sqlite3.connect('incidents.db')
    cursor = conn.cursor()

    # 2. Get the LATEST ticket that hasn't been analyzed yet (Order by ID Descending)
    cursor.execute("""
        SELECT ticket_id, device_name, raw_error_log 
        FROM incidents 
        WHERE ai_root_cause IS NULL 
        ORDER BY ticket_id DESC 
        LIMIT 1
    """)
    ticket = cursor.fetchone()

    if ticket:
        ticket_id, device_name, raw_log_json = ticket
        
        # Convert the string from the DB back into a Python dictionary
        try:
            raw_error_log = json.loads(raw_log_json)
        except json.JSONDecodeError:
            print(f"❌ Error: Ticket #{ticket_id} has invalid JSON data.")
            conn.close()
            exit()

        print(f"\n[S.I.C.R.O] Analyzing Ticket #{ticket_id} for {device_name}...")
        print("─"*55)

        # 3. Run the AI analysis
        ai_explanation = analyze_ticket(raw_error_log)
        print(ai_explanation)

        # 4. SAVE the explanation back to the database
        cursor.execute("UPDATE incidents SET ai_root_cause = ? WHERE ticket_id = ?", (ai_explanation, ticket_id))
        conn.commit()
        
        print("─"*55)
        print(f"✅ Analysis saved to DB for Ticket #{ticket_id}")
    else:
        print("\n[S.I.C.R.O] No new tickets found needing analysis.")

    conn.close()