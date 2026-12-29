"""Local operational commands. No device commands or sensitive metric labels."""
from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import time
import uuid
from contextlib import closing
from contextvars import ContextVar
from pathlib import Path

import httpx

from .config import Settings
from .db import Database

cycle_id: ContextVar[str] = ContextVar("cycle_id", default="")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        iid = getattr(record, "incident_id", None)
        return json.dumps({
            "time": round(record.created, 3), "level": record.levelname,
            "event": record.getMessage(), "incident_id": iid,
            "correlation_id": f"incident-{iid}" if iid else cycle_id.get() or uuid.uuid4().hex,
            "cycle_id": cycle_id.get() or None,
        })


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("intellinet")
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False
    # Transport log records can include request URLs and webhook paths.
    for name in ("httpx", "httpcore", "openai", "netmiko", "paramiko"):
        logging.getLogger(name).setLevel(logging.CRITICAL)


def heartbeat(db: Database, status: str) -> None:
    with db.tx() as cur:
        cur.execute("INSERT OR REPLACE INTO runtime VALUES ('engine', ?)",
                    (json.dumps({"at": time.time(), "status": status}),))


def metrics(db: Database) -> dict:
    """Latencies are in seconds. Unknown values remain null."""
    return db.one("""
        WITH closed AS (SELECT * FROM incidents WHERE mode='closed_loop')
        SELECT
          COUNT(*) AS incidents,
          ROUND(AVG(detection_time_s), 3) AS detection_s,
          ROUND(AVG(diagnosed_at-detected_at), 3) AS diagnosis_s,
          ROUND(AVG(remediated_at-COALESCE(approved_at,diagnosed_at)), 3) AS remediation_s,
          ROUND(AVG(CASE WHEN status='RESOLVED' THEN mttr_s END), 3) AS mttr_s,
          ROUND(100.0 * SUM(CASE WHEN resolution='AUTO' THEN 1 ELSE 0 END) /
                NULLIF(SUM(status IN ('RESOLVED','ESCALATED')),0),1) AS auto_resolution_pct,
          (SELECT ROUND(100.0 * AVG(decision='APPROVED'),1) FROM approvals
           WHERE incident_id IN (SELECT id FROM closed)) AS approval_pct,
          ROUND(100.0 * SUM(json_type(verify_result,'$.rollback') IS NOT NULL) /
                NULLIF(SUM(verified_at IS NOT NULL),0),1) AS rollback_pct,
          ROUND(100.0 * SUM(status='ESCALATED') /
                NULLIF(SUM(status IN ('RESOLVED','ESCALATED')),0),1) AS escalation_pct,
          COUNT(CASE WHEN json_extract(verify_result,'$.passed')=0 THEN 1 END) AS failed_verifications
        FROM closed
    """) or {}


def health(settings: Settings, component: str = "all") -> dict[str, bool]:
    checks: dict[str, bool] = {}
    if component in ("database", "engine", "all", "dashboard"):
        try:
            uri = Path(settings.db_path).resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=2)) as conn:
                conn.execute("SELECT id FROM incidents LIMIT 1")
                checks["database"] = True
                if component in ("engine", "all", "dashboard"):
                    row = conn.execute("SELECT value FROM runtime WHERE key='engine'").fetchone()
                    beat = json.loads(row[0]) if row else {}
                    checks["engine"] = (beat.get("status") == "ready"
                                        and 0 <= time.time() - beat["at"] <= 3 * settings.poll_interval_s + 30)
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
            checks["database"] = False
    if component == "simulator" or (settings.target_mode == "sim" and component in ("all", "dashboard")):
        try:
            response = httpx.get(settings.sim_base_url.rstrip("/") + "/healthz", timeout=2)
            checks["simulator"] = response.status_code == 200 and response.json().get("ready") is True
        except (httpx.HTTPError, ValueError, AttributeError):
            checks["simulator"] = False
    if component in ("all", "dashboard"):
        try:
            checks["dashboard"] = httpx.get("http://127.0.0.1:8501/_stcore/health", timeout=2).text.strip() == "ok"
        except httpx.HTTPError:
            checks["dashboard"] = False
    return checks


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("validate", "health", "metrics", "init-db"))
    parser.add_argument("component", nargs="?", default="all",
                        choices=("all", "simulator", "engine", "database", "dashboard"))
    args = parser.parse_args()
    try:
        settings = Settings.from_env()
        if args.command == "validate":
            print(json.dumps({"valid": True, "target": settings.target_mode, "mode": settings.mode}))
        elif args.command == "health":
            result = health(settings, args.component)
            print(json.dumps(result))
            if not all(result.values()):
                raise SystemExit(1)
        else:
            if args.command == "metrics" and not Path(settings.db_path).is_file():
                raise ValueError("Database does not exist")
            with closing(Database(settings.db_path)) as db:
                print(json.dumps(metrics(db) if args.command == "metrics" else {"initialized": True}))
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else "Database unavailable")


if __name__ == "__main__":
    main()
