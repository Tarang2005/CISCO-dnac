from intellinet.clock import VirtualClock
from intellinet.db import Database
from intellinet.eval import run_benchmark


def test_benchmark_closed_loop_beats_baseline_and_rolls_back_failed_fixes(tmp_path):
    db = Database(":memory:", VirtualClock(1_700_000_000.0))
    summary = run_benchmark(db=db, csv_dir=tmp_path)

    base = summary["modes"]["baseline"]
    cl = summary["modes"]["closed_loop"]

    # Closed-loop detects 100% of the 12 scenarios; legacy health<=30 baseline misses packet loss & congestion
    assert cl["detection_rate_pct"] == 100.0
    assert base["detection_rate_pct"] < cl["detection_rate_pct"]

    # Closed-loop diagnosis accuracy is 100%, resolves 100% of fixable scenarios, and rolls back 100% of failed fixes
    assert cl["diagnosis_accuracy_pct"] == 100.0
    assert cl["auto_resolution_rate_fixable_pct"] == 100.0
    assert base["auto_resolution_rate_all_pct"] == 0.0
    assert cl["rollback_safety_pct"] == 100.0

    # Closed-loop MTTR (~27.5s) is over 90% lower than baseline manual repair MTTR (480s)
    assert cl["avg_mttr_s"] < 40.0
    assert base["avg_mttr_s"] >= 480.0
    assert (tmp_path / "latest_benchmark.csv").exists()
