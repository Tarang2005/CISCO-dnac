import subprocess
import time
import sys

def run_stage(script_name, description, arg=None):
    """Executes a script and optionally passes a command-line argument."""
    print(f"\n[S.I.C.R.O.] >>> {description}...")
    cmd = [sys.executable, script_name]
    if arg:
        cmd.append(arg)
    
    try:
        subprocess.run(cmd, check=True)
        print(f"✅ {script_name} completed.")
    except subprocess.CalledProcessError:
        print(f"❌ Error executing {script_name}")
    except FileNotFoundError:
        print(f"❌ Script not found: {script_name}")

def start_autonomous_demo():
    print("="*60)
    print("      S.I.C.R.O. AUTONOMOUS PIPELINE ENGINE")
    print("="*60)
    
    # STAGE 1: DETECTION (Uses '2' for sw2 CPU Spike)
    run_stage("simulate_failure.py", "Stage 1: Injecting sw2 CPU Anomaly", arg="2")
    
    print("\n⏳ Syncing Telemetry with Dashboard (5s)...")
    time.sleep(5) 

    # STAGE 2: AI ANALYSIS (Updated Filename)
    run_stage("genai.py", "Stage 2: Generating GenAI Root Cause Analysis")
    
    print("\n⏳ Finalizing Incident Archive (3s)...")
    time.sleep(3)

    # STAGE 3: ALERTING (Updated Filename)
    run_stage("webhook.py", "Stage 3: Broadcasting Alert to Discord")

    print("\n" + "-"*60)
    print("🚀 INCIDENT BROADCAST COMPLETE")
    print("Dashboard Status: [RED / OPEN]")
    print("-"*60)

    # STAGE 4: REMEDIATION
    input("\n[ACTION REQUIRED] Press Enter to execute Self-Healing...")
    
    # Using 'all' to ensure all open issues are cleared in one go
    run_stage("manual_resolver.py", "Stage 4: Applying Remediation Logic", arg="all")
    
    print("\n✅ System Healed. Dashboard Status: [GREEN / RESOLVED]")
    print("="*60)

if __name__ == "__main__":
    start_autonomous_demo()