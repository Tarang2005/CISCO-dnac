import json
import os
from openai import OpenAI
from dotenv import load_dotenv

# ─── CONFIG ───────────────────────────────────────────────────────────────────
# Load environment variables from the .env file
load_dotenv()

# Initialize the client to use Groq's ultra-fast LPU network
# It will pull the GROQ_API_KEY from your .env file automatically
client = OpenAI(
    api_key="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",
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
        # Using Llama 3 (8 Billion parameters) - it is incredibly fast and completely free on Groq
        response = client.chat.completions.create(
            model="llama-3.1-8b-instant", 
            messages=[
                {"role": "system", "content": "You are a precise and analytical network engineering AI."},
                {"role": "user", "content": prompt}
            ],
            temperature=0.1, # Kept very low for factual, deterministic log parsing
            max_tokens=300   
        )
        
        explanation = response.choices[0].message.content.strip()
        return explanation

    except Exception as e:
        return f"Error processing telemetry: {e}"

# ─── TEST EXECUTION ───────────────────────────────────────────────────────────
if __name__ == "__main__":
    # A mock log to test the pipeline before connecting it back to your SQLite DB
    sample_log = {
        "timestamp": "2026-03-23T21:05:00Z",
        "device": "sw2",
        "ip": "10.10.20.176",
        "interface": "GigabitEthernet0/1",
        "error_code": "OSPF-5-ADJCHG",
        "message": "Process 1, Nbr 10.10.20.177 from FULL to DOWN, Neighbor Down: Dead timer expired"
    }
    
    print("\n  Sending telemetry to Groq (Llama 3)...")
    print("─"*55)
    
    result = analyze_ticket(sample_log)
    
    print(f"\n{result}\n")
    print("─"*55)