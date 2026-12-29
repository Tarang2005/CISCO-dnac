"""Comparative Evaluation Harness (Slide 9 Objective 7).

Evaluates **Intelli-Net (Closed-Loop)** against the **Monitoring-Only Baseline**
(minor-project `overallHealth <= 30` threshold + manual engineer repair) across
12 fault scenarios spanning:
  - All 4 target issue classes (HIGH_CPU, PACKET_LOSS, INTERFACE_FAILURE, CONGESTION)
  - Low-risk zero-touch fixes and high-risk one-tap operator-approved fixes
  - Failed-fix scenarios that must trigger Auto-Rollback (`configure replace`) + Escalation
  - Unfixable physical faults that must escalate cleanly without touching the device

Writes results to both `eval_results` in SQLite (rendered in the Streamlit NOC
dashboard) and `eval_results/benchmark_<run_id>.csv`.

Run:  python -m intellinet.eval
"""
from __future__ import annotations

import csv
import os
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from .clock import VirtualClock
from .config import PROJECT_ROOT, Settings, Thresholds
from .db import Database
from .drivers import SimDriver
from .engine import SelfHealingEngine
from .models import Status
from .sim.model import Network
from .sim.server import create_app


@dataclass(frozen=True)
class EvalScenario:
    name: str
    device: str
    issue_type: str
    cause: str
    interface: str | None = None
    params: dict = field(default_factory=dict)
    expect_fixable: bool = True
    expect_rollback: bool = False


BENCHMARK_SCENARIOS: tuple[EvalScenario, ...] = (
    # Fixable closed-loop scenarios (8)
    EvalScenario("cpu_debug_left_on", "sw1", "HIGH_CPU", "DEBUG_ENABLED"),
    EvalScenario("cpu_arp_punt_flood", "sw2", "HIGH_CPU", "CONTROL_PLANE_FLOOD"),
    EvalScenario("intf_admin_down_access", "sw1", "INTERFACE_FAILURE", "ADMIN_SHUTDOWN", "GigabitEthernet1/0/5"),
    EvalScenario("intf_admin_down_uplink", "sw3", "INTERFACE_FAILURE", "ADMIN_SHUTDOWN", "GigabitEthernet1/0/1"),
    EvalScenario("intf_errdisable_bpdu", "sw2", "INTERFACE_FAILURE", "ERR_DISABLED", "GigabitEthernet1/0/7"),
    EvalScenario("loss_duplex_mismatch", "sw4", "PACKET_LOSS", "DUPLEX_MISMATCH", "GigabitEthernet1/0/6"),
    EvalScenario("cong_unshaped_bulk", "sw1", "CONGESTION", "BULK_TRAFFIC_UNSHAPED", "GigabitEthernet1/0/1"),
    EvalScenario("cong_speed_throttled", "sw2", "CONGESTION", "SPEED_MISCONFIG", "GigabitEthernet1/0/1"),
    # Failed-fix scenarios -> must verify FAIL, auto-rollback config, and escalate (2)
    EvalScenario(
        "intf_errdisable_persistent_loop", "sw3", "INTERFACE_FAILURE", "ERR_DISABLED",
        "GigabitEthernet1/0/7", params={"persistent": True},
        expect_fixable=False, expect_rollback=True,
    ),
    EvalScenario(
        "cong_priority_overload_rollback", "sw4", "CONGESTION", "BULK_TRAFFIC_UNSHAPED",
        "GigabitEthernet1/0/1", params={"bulk_mbps": 400, "priority_overload": True, "base_out_mbps": 1100},
        expect_fixable=False, expect_rollback=True,
    ),
    # Unfixable physical scenarios -> must escalate immediately with 0 config writes (2)
    EvalScenario(
        "intf_cable_unplugged", "sw2", "INTERFACE_FAILURE", "PHYSICAL_LINK_DOWN",
        "GigabitEthernet1/0/8", expect_fixable=False, expect_rollback=False,
    ),
    EvalScenario(
        "loss_bad_cable_crc", "sw1", "PACKET_LOSS", "PHYSICAL_MEDIA_ERRORS",
        "GigabitEthernet1/0/5", expect_fixable=False, expect_rollback=False,
    ),
)


def _resolve_llm_provider(preferred: str, base_url: str) -> str:
    if preferred == "rules":
        return "rules"
    try:
        httpx.get(f"{base_url.rstrip('/')}/models", timeout=0.5)
        return preferred
    except Exception:
        return "rules"


def run_single_trial(
    sc: EvalScenario,
    mode: str,
    *,
    llm_provider: str = "rules",
    poll_interval_s: float = 15.0,
    verify_wait_s: float = 20.0,
    operator_approval_delay_s: float = 15.0,
    manual_repair_delay_s: float = 480.0,
) -> dict:
    clock = VirtualClock(1_700_000_000.0)
    net = Network(clock.now)
    client = TestClient(create_app(net, clock))
    trial_db = Database(":memory:", clock)
    allowlist = ["sw1", "sw2", "sw3", "sw4", "dist1"]

    settings = Settings(
        target_mode="sim",
        mode=mode,
        llm_provider=llm_provider,
        write_allowlist=allowlist,
        poll_interval_s=poll_interval_s,
        verify_wait_s=verify_wait_s,
        thresholds=Thresholds(consecutive_polls=2),
    )
    driver = SimDriver(write_allowlist=allowlist, client=client)
    engine = SelfHealingEngine(settings, trial_db, driver, clock)

    # Healthy warm-up poll
    clock.advance(5.0)
    engine.step()

    # Inject fault mid-way between two polling intervals (realistic arrival offset)
    clock.advance(poll_interval_s / 2.0)
    fault = net.inject(sc.device, sc.issue_type, sc.cause, sc.interface, sc.params)
    hints = {(sc.device, sc.issue_type, None if sc.issue_type == "HIGH_CPU" else fault.interface): (fault.injected_at, sc.cause)}

    # Poll up to 4 intervals for detection
    for idx in range(4):
        clock.advance(poll_interval_s / 2.0 if idx == 0 else poll_interval_s)
        engine.step(fault_hints=hints)
        if trial_db.all_incidents():
            break

    incidents = trial_db.all_incidents()
    if not incidents:
        return {
            "mode": mode,
            "scenario": sc.name,
            "issue_type": sc.issue_type,
            "ground_truth": sc.cause,
            "detected": 0,
            "detection_time_s": None,
            "diagnosed_cause": None,
            "diagnosis_correct": None,
            "playbook_id": None,
            "outcome": "MISSED",
            "auto_resolved": 0,
            "mttr_s": None,
            "rolled_back": 0,
            "llm_source": None,
            "notes": "Undetected by legacy overallHealth <= 30 threshold",
        }

    inc = incidents[0]
    iid = inc["id"]

    if mode == "baseline":
        if sc.expect_fixable:
            clock.advance(manual_repair_delay_s)
            inc = engine.resolve_baseline_manually(iid, "human_engineer")
            outcome = "MANUAL"
        else:
            outcome = "ALERTED_UNFIXABLE"
        return {
            "mode": mode,
            "scenario": sc.name,
            "issue_type": sc.issue_type,
            "ground_truth": sc.cause,
            "detected": 1,
            "detection_time_s": round(inc["detection_time_s"], 2) if inc["detection_time_s"] is not None else None,
            "diagnosed_cause": inc["root_cause_category"],
            "diagnosis_correct": int(inc["root_cause_category"] == sc.cause),
            "playbook_id": None,
            "outcome": outcome,
            "auto_resolved": 0,
            "mttr_s": inc["mttr_s"],
            "rolled_back": 0,
            "llm_source": inc["diagnosis_source"],
            "notes": "Monitoring-only baseline (manual engineer repair)",
        }

    # Closed-loop mode: if high-risk, simulate one-tap operator approval after operator_approval_delay_s
    if inc["status"] == Status.AWAITING_APPROVAL.value:
        clock.advance(operator_approval_delay_s)
        trial_db.decide_approval(iid, "APPROVED", "noc_operator", "discord")
        engine.step(fault_hints=hints)
        inc = trial_db.incident(iid)

    if inc["status"] == Status.VERIFYING.value:
        clock.advance(verify_wait_s)
        engine.step(fault_hints=hints)
        inc = trial_db.incident(iid)

    verification = json.loads(inc["verify_result"] or "{}")
    rolled_back = int(verification.get("rollback", {}).get("hash_verified") is True)
    if inc["status"] == Status.RESOLVED.value:
        outcome = "APPROVED_RESOLVED" if inc.get("resolution") == "APPROVED" else "AUTO_RESOLVED"
        auto_res = 1
    else:
        outcome = "ESCALATED"
        auto_res = 0

    return {
        "mode": mode,
        "scenario": sc.name,
        "issue_type": sc.issue_type,
        "ground_truth": sc.cause,
        "detected": 1,
        "detection_time_s": round(inc["detection_time_s"], 2) if inc["detection_time_s"] is not None else None,
        "diagnosed_cause": inc["root_cause_category"],
        "diagnosis_correct": int(inc["root_cause_category"] == sc.cause),
        "playbook_id": inc["playbook_id"],
        "outcome": outcome,
        "auto_resolved": auto_res,
        "mttr_s": inc["mttr_s"],
        "rolled_back": rolled_back,
        "llm_source": inc["diagnosis_source"],
        "notes": inc.get("escalation_reason") or inc.get("resolution") or "",
    }


def run_benchmark(
    db: Database | None = None,
    csv_dir: Path | None = None,
    scenarios: tuple[EvalScenario, ...] = BENCHMARK_SCENARIOS,
) -> dict:
    settings = Settings.from_env()
    target_db = db or Database(settings.db_path)
    provider = _resolve_llm_provider(settings.llm_provider, settings.llm_base_url)
    run_id = uuid.uuid4().hex[:8]
    rows: list[dict] = []

    for mode in ("baseline", "closed_loop"):
        for sc in scenarios:
            row = run_single_trial(sc, mode, llm_provider=provider)
            row["run_id"] = run_id
            target_db.add_eval_result(**row)
            rows.append(row)

    out_dir = csv_dir or Path(os.getenv("EVAL_DIR", str(PROJECT_ROOT / "eval_results")))
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / f"benchmark_{run_id}.csv"
    latest_csv = out_dir / "latest_benchmark.csv"
    fieldnames = [
        "run_id", "mode", "scenario", "issue_type", "ground_truth", "detected",
        "detection_time_s", "diagnosed_cause", "diagnosis_correct", "playbook_id",
        "outcome", "auto_resolved", "mttr_s", "rolled_back", "llm_source", "notes",
    ]
    for path in (csv_path, latest_csv):
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

    summary = summarize_benchmark(rows, scenarios)
    summary["run_id"] = run_id
    summary["csv_path"] = str(csv_path)
    if db is None:
        target_db.close()
    return summary


def summarize_benchmark(
    rows: list[dict], scenarios: tuple[EvalScenario, ...] = BENCHMARK_SCENARIOS
) -> dict:
    fixable_names = {s.name for s in scenarios if s.expect_fixable}
    rollback_names = {s.name for s in scenarios if s.expect_rollback}
    by_mode: dict[str, dict] = {}

    for mode in ("baseline", "closed_loop"):
        mrows = [r for r in rows if r["mode"] == mode]
        det = [r for r in mrows if r["detected"]]
        det_times = [r["detection_time_s"] for r in det if r["detection_time_s"] is not None]
        mttrs = [r["mttr_s"] for r in mrows if r["mttr_s"] is not None]
        diag = [r["diagnosis_correct"] for r in det if r["diagnosis_correct"] is not None]
        fix_rows = [r for r in mrows if r["scenario"] in fixable_names]
        rb_rows = [r for r in mrows if r["scenario"] in rollback_names]

        by_mode[mode] = {
            "trials": len(mrows),
            "unattended": sum(r["outcome"] == "AUTO_RESOLVED" for r in mrows),
            "approved_resolutions": sum(r["outcome"] == "APPROVED_RESOLVED" for r in mrows),
            "detection_rate_pct": round(100.0 * len(det) / len(mrows), 1) if mrows else 0.0,
            "avg_detection_time_s": round(sum(det_times) / len(det_times), 2) if det_times else None,
            "diagnosis_accuracy_pct": round(100.0 * sum(diag) / len(diag), 1) if diag else None,
            "auto_resolution_rate_all_pct": round(
                100.0 * sum(r["auto_resolved"] for r in mrows) / len(mrows), 1
            ) if mrows else 0.0,
            "auto_resolution_rate_fixable_pct": round(
                100.0 * sum(r["auto_resolved"] for r in fix_rows) / len(fix_rows), 1
            ) if fix_rows else 0.0,
            "avg_mttr_s": round(sum(mttrs) / len(mttrs), 2) if mttrs else None,
            "rollback_safety_pct": round(
                100.0 * sum(r["rolled_back"] for r in rb_rows) / len(rb_rows), 1
            ) if rb_rows else None,
        }
    return {"modes": by_mode, "rows": rows}


def main() -> None:  # pragma: no cover
    res = run_benchmark()
    print(f"\n=== Intelli-Net simulation {res['run_id']} ===")
    print("Virtual time. Assumed manual closure 480s and approval delay 15s. MTTR includes resolved trials only.")
    for mode, stats in res["modes"].items():
        rollback = f"{stats['rollback_safety_pct']}%" if mode == "closed_loop" else "N/A"
        print(
            f"[{mode:<11}] Detect: {stats['detection_rate_pct']:>5.1f}% "
            f"(avg {stats['avg_detection_time_s']}s) | "
            f"Diag Acc: {stats['diagnosis_accuracy_pct']}% | "
            f"Unattended: {stats['unattended']} | Approved: {stats['approved_resolutions']} | "
            f"Verified automation incl. approvals (fixable/all): {stats['auto_resolution_rate_fixable_pct']}% / "
            f"{stats['auto_resolution_rate_all_pct']}% | "
            f"Avg MTTR: {stats['avg_mttr_s']}s | "
            f"Verified rollback trials: {rollback}"
        )
    print(f"CSV saved to: {res['csv_path']}\n")


if __name__ == "__main__":  # pragma: no cover
    main()
