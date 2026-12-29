from pathlib import Path
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent


def test_dashboard_renders_cleanly_and_supports_live_fault_and_approval(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "ui_test.db"))
    monkeypatch.setenv("LLM_PROVIDER", "rules")

    at = AppTest.from_file(ROOT / "dashboard.py", default_timeout=30)
    at.run()
    assert len(at.exception) == 0

    # Select a HIGH-risk scenario in the sidebar ("Interface Down — Uplink Trunk Shut Gi1/0/1...")
    at.sidebar.selectbox[1].select(
        "Interface Down — Uplink Trunk Shut Gi1/0/1 (High Risk → Needs Approval)"
    )
    # Click "🚨 Inject Fault & Run Loop"
    at.sidebar.button[0].click().run()
    assert len(at.exception) == 0

    # The One-Tap Operator Approval banner should now render "✅ Approve Fix" in the main view
    approve_buttons = [b for b in at.button if "Approve Fix" in b.label]
    assert len(approve_buttons) == 1

    # Click "✅ Approve Fix" -> executes backup, playbook, fresh-telemetry verification -> RESOLVED
    approve_buttons[0].click().run()
    assert len(at.exception) == 0
    assert len([b for b in at.button if "Approve Fix" in b.label]) == 0
