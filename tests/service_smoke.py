"""Opt-in localhost smoke test for three services. Run from the project root."""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from intellinet.demo import demo_env


def wait_for(check, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if result := check():
                return result
        except httpx.TransportError:
            pass
        time.sleep(0.4)
    raise TimeoutError("Service smoke test timed out")


def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 8501))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    directory = Path(tempfile.mkdtemp(prefix="intellinet-service-"))
    env = demo_env(directory)
    url = f"http://127.0.0.1:{port}"
    env.update(SIM_BASE_URL=url, SIM_PORT=str(port), DASHBOARD_RUNTIME="service",
               POLL_INTERVAL_S="1", VERIFY_WAIT_S="4", DASHBOARD_APPROVAL_TOKEN="")
    os.environ.clear()
    os.environ.update(env)
    from intellinet.config import Settings
    from intellinet.db import Database
    from intellinet.ops import health
    from streamlit.testing.v1 import AppTest

    cfg = Settings.from_env()
    db = Database(cfg.db_path)
    children = []

    def launch(*args):
        children.append(subprocess.Popen([sys.executable, "-m", *args], cwd=ROOT,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))

    def ticket(device, status):
        return db.one("SELECT * FROM incidents WHERE device=? AND status=?", (device, status))

    try:
        launch("intellinet.sim.server")
        wait_for(lambda: httpx.get(url + "/healthz", timeout=1).json()["ready"])
        launch("intellinet.engine")
        launch("streamlit", "run", "dashboard.py", "--server.headless=true", "--server.address=127.0.0.1",
               "--server.port=8501")
        wait_for(lambda: all(health(cfg).values()))
        print("Service health", health(cfg), flush=True)
        panel = AppTest.from_file(ROOT / "dashboard.py", default_timeout=60).run()
        assert not panel.exception
        scenarios = panel.sidebar.selectbox[1]
        scenarios.select(next(x for x in scenarios.options if "Uplink Trunk" in x))
        panel.sidebar.button[0].click().run()
        wait_for(lambda: ticket("sw1", "AWAITING_APPROVAL"))
        panel.run()
        next(b for b in panel.button if "Approve Fix" in b.label).click().run()
        resolved = wait_for(lambda: ticket("sw1", "RESOLVED"))
        assert resolved["resolution"] == "APPROVED" and json.loads(resolved["verify_result"])["passed"]
        print("Approved uplink verified", flush=True)
        panel.sidebar.selectbox[0].select("sw4")
        scenarios = panel.sidebar.selectbox[1]
        scenarios.select(next(x for x in scenarios.options if "Priority Overload" in x))
        panel.sidebar.button[0].click().run()
        escalated = wait_for(lambda: ticket("sw4", "ESCALATED"))
        result = json.loads(escalated["verify_result"])
        assert not result["passed"] and result["rollback"]["hash_verified"]
        panel.run()
        assert not panel.exception
        assert len(db.all_incidents()) == 2
        print("Priority overload escalated with verified rollback", flush=True)
    finally:
        for process in reversed(children):
            process.terminate()
            process.wait(timeout=15)
        db.close()


if __name__ == "__main__":
    main()
