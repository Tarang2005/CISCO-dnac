"""Run an isolated, repeatable panel session from PowerShell or a POSIX shell."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def demo_env(folder: Path) -> dict[str, str]:
    env = dict(os.environ)
    for key in list(env):
        if key.startswith(("DISCORD_", "DNAC_", "SIM_", "LAB_", "LLM_")):
            del env[key]
    env.update(
        HTTP_TIMEOUT_S="10", SSH_TIMEOUT_S="15", RETRIES="1", DASHBOARD_APPROVAL_TOKEN="", TARGET_MODE="sim", ENGINE_MODE="closed_loop", LLM_PROVIDER="rules",
        DASHBOARD_RUNTIME="embedded", DB_PATH=str(folder / "demo.db"),
        WRITE_ALLOWLIST="sw1,sw2,sw3,sw4,dist1", EVAL_DIR=str(folder / "evaluation"),
        PYTHON_DOTENV_DISABLED="1", STREAMLIT_BROWSER_GATHER_USAGE_STATS="false",
        CONSECUTIVE_POLLS="2", POLL_INTERVAL_S="15", VERIFY_WAIT_S="20", APPROVAL_TIMEOUT_S="600",
        CPU_HIGH_PCT="80", CPU_OK_PCT="70", LOSS_PCT="1", CONGESTION_UTIL_PCT="90",
        CONGESTION_DROP_PCT="0.5", PYTHONUTF8="1",
    )
    return env


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify all demo outcomes and exit without opening a browser")
    args = parser.parse_args()
    folder = Path(tempfile.mkdtemp(prefix="intellinet-"))
    env = demo_env(folder)
    print(f"Isolated simulation directory {folder}", flush=True)

    def run(*command: str) -> None:
        subprocess.run([sys.executable, "-m", *command], env=env, check=True,
                       cwd=Path(__file__).resolve().parent.parent)

    run("intellinet.ops", "validate")
    run("intellinet.eval")
    # Keep benchmark results but start the interactive network in its own
    # process. Pending proposals must belong to its in-memory switch state.
    interactive = folder / "interactive.db"
    if not args.check:
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(env["DB_PATH"])) as src, closing(sqlite3.connect(interactive)) as dest:
            src.backup(dest)
    run("intellinet.engine", "--demo")
    run("intellinet.ops", "metrics")
    verify_trace(env["DB_PATH"])
    print("Verified four simulated incidents and 24 benchmark trials.", flush=True)
    if not args.check:
        env.update(DB_PATH=str(interactive), INTELLINET_PANEL_DEMO="1")
        run("streamlit", "run", "dashboard.py", "--server.address=127.0.0.1")


def verify_trace(path: str) -> None:
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db:
        results = db.execute("""
            SELECT device, resolution, json_extract(verify_result, '$.passed'),
                   json_extract(verify_result, '$.rollback.hash_verified')
            FROM incidents ORDER BY device
        """).fetchall()
        if results != [("sw1", "AUTO", 1, None), ("sw2", "AUTO", 1, None),
                       ("sw3", "APPROVED", 1, None), ("sw4", "ESCALATED", 0, 1)]:
            raise RuntimeError("Unexpected demonstration outcome")
        counts = db.execute("SELECT mode, COUNT(*) FROM eval_results GROUP BY mode ORDER BY mode").fetchall()
        if counts != [("baseline", 12), ("closed_loop", 12)]:
            raise RuntimeError("Incomplete benchmark")


if __name__ == "__main__":
    main()
