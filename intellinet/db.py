"""SQLite persistence: incidents, telemetry, evidence, config backups, approvals,
outbox (Discord), audit log and evaluation results.

Every pipeline step writes to `audit_log` ("every step logged" in the
architecture diagram). The engine, Discord bot and dashboard are separate
processes and share this file (WAL mode).
"""
from __future__ import annotations

import hashlib
import logging
import json
import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Iterator

from .clock import Clock
from .models import ACTIVE_STATUSES

SCHEMA = """
CREATE TABLE IF NOT EXISTS runtime (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approval_scope (
    approval_id INTEGER PRIMARY KEY,
    expires_at REAL NOT NULL,
    proposal TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fault_holds (
    device TEXT NOT NULL, issue_type TEXT NOT NULL, interface TEXT NOT NULL,
    PRIMARY KEY (device, issue_type, interface)
);

CREATE TABLE IF NOT EXISTS telemetry_samples (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            REAL    NOT NULL,
    device        TEXT    NOT NULL,
    ip            TEXT,
    overall_health INTEGER,
    reachability  TEXT,
    cpu_pct       REAL,
    memory_pct    REAL,
    interfaces    TEXT          -- JSON: per-interface status, rates, deltas
);
CREATE INDEX IF NOT EXISTS ix_tel_device_ts ON telemetry_samples(device, ts);

CREATE TABLE IF NOT EXISTS incidents (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    mode                 TEXT NOT NULL DEFAULT 'closed_loop',
    device               TEXT NOT NULL,
    ip                   TEXT,
    issue_type           TEXT NOT NULL,
    interface            TEXT,
    status               TEXT NOT NULL,
    trigger              TEXT,           -- JSON: detector reading that opened it
    fault_injected_at    REAL,           -- known only in sim/lab runs
    detected_at          REAL NOT NULL,
    diagnosed_at         REAL,
    approval_requested_at REAL,
    approved_at          REAL,
    remediated_at        REAL,
    verified_at          REAL,
    closed_at            REAL,
    detection_time_s     REAL,
    mttr_s               REAL,
    root_cause_category  TEXT,
    root_cause           TEXT,
    diagnosis            TEXT,           -- JSON: full validated diagnosis
    diagnosis_source     TEXT,           -- llm | rules | llm->rules
    confidence           REAL,
    playbook_id          TEXT,
    playbook_params      TEXT,           -- JSON
    risk                 TEXT,
    risk_reasons         TEXT,           -- JSON list
    backup_id            INTEGER,
    verify_result        TEXT,           -- JSON
    resolution           TEXT,           -- AUTO | APPROVED | ESCALATED | MANUAL
    escalation_reason    TEXT,
    ground_truth_cause   TEXT,           -- evaluation only
    verify_due_at        REAL
);
CREATE INDEX IF NOT EXISTS ix_inc_status ON incidents(status);

CREATE TABLE IF NOT EXISTS evidence (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id   INTEGER NOT NULL,
    collected_at  REAL NOT NULL,
    kind          TEXT NOT NULL,         -- cli | counters | topology | health
    name          TEXT,
    payload       TEXT
);

CREATE TABLE IF NOT EXISTS config_backups (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id   INTEGER,
    device        TEXT NOT NULL,
    created_at    REAL NOT NULL,
    config_text   TEXT NOT NULL,
    sha256        TEXT NOT NULL,
    device_file   TEXT                   -- flash: copy used by configure replace
);

CREATE TABLE IF NOT EXISTS approvals (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id   INTEGER NOT NULL,
    requested_at  REAL NOT NULL,
    decided_at    REAL,
    decision      TEXT NOT NULL DEFAULT 'PENDING',  -- PENDING|APPROVED|REJECTED|EXPIRED
    decided_by    TEXT,
    channel       TEXT
);

CREATE TABLE IF NOT EXISTS outbox (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    REAL NOT NULL,
    kind          TEXT NOT NULL,         -- ALERT|APPROVAL_REQUEST|ESCALATION|RESOLVED|ROLLBACK
    incident_id   INTEGER,
    payload       TEXT NOT NULL,
    sent_at       REAL,
    channel_ref   TEXT
);

CREATE TABLE IF NOT EXISTS audit_log (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            REAL NOT NULL,
    incident_id   INTEGER,
    stage         TEXT NOT NULL,
    actor         TEXT NOT NULL,         -- ENGINE|MCP_READ|MCP_WRITE|LLM|OPERATOR|DETECTOR
    action        TEXT NOT NULL,
    ok            INTEGER NOT NULL DEFAULT 1,
    detail        TEXT
);
CREATE INDEX IF NOT EXISTS ix_audit_inc ON audit_log(incident_id);

CREATE TABLE IF NOT EXISTS eval_results (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id           TEXT NOT NULL,
    created_at       REAL NOT NULL,
    mode             TEXT NOT NULL,      -- closed_loop | baseline
    scenario         TEXT NOT NULL,
    issue_type       TEXT NOT NULL,
    ground_truth     TEXT,
    detected         INTEGER,
    detection_time_s REAL,
    diagnosed_cause  TEXT,
    diagnosis_correct INTEGER,
    playbook_id      TEXT,
    outcome          TEXT,               -- AUTO_RESOLVED|APPROVED_RESOLVED|ESCALATED|MISSED|MANUAL
    auto_resolved    INTEGER,
    mttr_s           REAL,
    rolled_back      INTEGER,
    llm_source       TEXT,
    notes            TEXT
);
"""


def _dump(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, default=str)


class Database:
    def __init__(self, path: str, clock: Clock | None = None):
        self.path = path
        self.clock = clock or Clock()
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self._conn.row_factory = sqlite3.Row
        if path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def bind(self, target: str, mode: str, runtime: str) -> None:
        """Never resume another network's tickets or let a demo approve them."""
        scope = json.dumps([target, mode, runtime])
        with self.tx() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT value FROM runtime WHERE key='scope'").fetchone()
            if row is None:
                if c.execute("SELECT 1 FROM incidents WHERE status NOT IN ('RESOLVED','ESCALATED')").fetchone():
                    raise ValueError("Unscoped pending incidents. Use a fresh DB_PATH and review the old database.")
                c.execute("INSERT INTO runtime VALUES ('scope', ?)", (scope,))
            elif row[0] != scope:
                raise ValueError("DB_PATH belongs to a different mode or network. Choose a separate database.")

    def incident(self, incident_id: int) -> dict:
        row = self.get_incident(incident_id)
        if not row:
            raise ValueError("Incident not found")
        return row

    def claim_change(self, incident_id: int, expected: str) -> bool:
        with self.tx() as c:
            c.execute(
                "UPDATE incidents SET status='REMEDIATING' WHERE id=? AND status=? AND mode='closed_loop' "
                "AND NOT EXISTS (SELECT 1 FROM incidents AS other WHERE other.device=incidents.device "
                "AND other.id<>incidents.id AND other.status IN ('REMEDIATING','VERIFYING','ROLLED_BACK'))",
                (incident_id, expected),
            )
            return c.rowcount == 1

    # ── low level ────────────────────────────────────────────────────────
    @contextmanager
    def tx(self) -> Iterator[sqlite3.Cursor]:
        with self._lock:
            cur = self._conn.cursor()
            try:
                yield cur
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def query(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple = ()) -> dict | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def close(self) -> None:
        self._conn.close()

    # ── audit ────────────────────────────────────────────────────────────
    def audit(self, stage: str, actor: str, action: str, *, incident_id: int | None = None,
              ok: bool = True, detail: Any = None) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO audit_log(ts, incident_id, stage, actor, action, ok, detail) "
                "VALUES (?,?,?,?,?,?,?)",
                (self.clock.now(), incident_id, stage, actor, action, int(ok), _dump(detail)),
            )

        logging.getLogger("intellinet.audit").info("%s.%s.%s", stage, action, "ok" if ok else "failed",
                                                   extra={"incident_id": incident_id})

    # ── telemetry ────────────────────────────────────────────────────────
    def add_sample(self, ts: float, device: str, ip: str, overall_health: int | None,
                   reachability: str, cpu_pct: float | None, memory_pct: float | None,
                   interfaces: dict) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO telemetry_samples(ts, device, ip, overall_health, reachability, "
                "cpu_pct, memory_pct, interfaces) VALUES (?,?,?,?,?,?,?,?)",
                (ts, device, ip, overall_health, reachability, cpu_pct, memory_pct,
                 json.dumps(interfaces)),
            )

    def latest_samples(self) -> list[dict]:
        return self.query(
            "SELECT * FROM telemetry_samples WHERE id IN "
            "(SELECT MAX(id) FROM telemetry_samples GROUP BY device) ORDER BY device"
        )

    # ── incidents ────────────────────────────────────────────────────────
    def create_incident(self, *, device: str, ip: str, issue_type: str, interface: str | None,
                        status: str, trigger: dict, detected_at: float, mode: str,
                        fault_injected_at: float | None = None,
                        ground_truth_cause: str | None = None) -> int:
        detection_time = (detected_at - fault_injected_at) if fault_injected_at is not None else None
        with self.tx() as c:
            c.execute(
                "INSERT INTO incidents(mode, device, ip, issue_type, interface, status, trigger, "
                "detected_at, fault_injected_at, detection_time_s, ground_truth_cause) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (mode, device, ip, issue_type, interface, status, _dump(trigger), detected_at,
                 fault_injected_at, detection_time, ground_truth_cause),
            )
            return int(c.lastrowid or 0)

    def update_incident(self, incident_id: int, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = tuple(_dump(v) if isinstance(v, (dict, list)) else v for v in fields.values())
        with self.tx() as c:
            c.execute(f"UPDATE incidents SET {cols} WHERE id = ?", vals + (incident_id,))

    def get_incident(self, incident_id: int) -> dict | None:
        return self.one("SELECT * FROM incidents WHERE id = ?", (incident_id,))

    def active_incident(self, device: str, issue_type: str, interface: str | None) -> dict | None:
        marks = ",".join("?" * len(ACTIVE_STATUSES))
        return self.one(
            f"SELECT * FROM incidents WHERE device = ? AND issue_type = ? "
            f"AND IFNULL(interface,'') = IFNULL(?, '') AND status IN ({marks}) "
            f"ORDER BY id DESC LIMIT 1",
            (device, issue_type, interface, *ACTIVE_STATUSES),
        )

    def incidents_with_status(self, *statuses: str) -> list[dict]:
        marks = ",".join("?" * len(statuses))
        return self.query(f"SELECT * FROM incidents WHERE status IN ({marks}) ORDER BY id", statuses)

    def all_incidents(self) -> list[dict]:
        return self.query("SELECT * FROM incidents ORDER BY id DESC")

    # ── evidence ─────────────────────────────────────────────────────────
    def add_evidence(self, incident_id: int, kind: str, name: str, payload: Any) -> None:
        with self.tx() as c:
            c.execute(
                "INSERT INTO evidence(incident_id, collected_at, kind, name, payload) VALUES (?,?,?,?,?)",
                (incident_id, self.clock.now(), kind, name, _dump(payload)),
            )

    def evidence_for(self, incident_id: int) -> list[dict]:
        return self.query("SELECT * FROM evidence WHERE incident_id = ? ORDER BY id", (incident_id,))

    # ── config backups ───────────────────────────────────────────────────
    def add_backup(self, incident_id: int | None, device: str, config_text: str,
                   device_file: str | None) -> int:
        digest = hashlib.sha256(config_text.encode()).hexdigest()
        with self.tx() as c:
            c.execute(
                "INSERT INTO config_backups(incident_id, device, created_at, config_text, sha256, device_file) "
                "VALUES (?,?,?,?,?,?)",
                (incident_id, device, self.clock.now(), "[stored on device only]", digest, device_file),
            )
            return int(c.lastrowid or 0)

    def get_backup(self, backup_id: int) -> dict | None:
        return self.one("SELECT * FROM config_backups WHERE id = ?", (backup_id,))

    # ── approvals ────────────────────────────────────────────────────────
    def _proposal(self, incident_id: int) -> str:
        inc = self.get_incident(incident_id) or {}
        return json.dumps([inc.get(k) for k in (
            "device", "issue_type", "interface", "root_cause_category", "playbook_id",
            "playbook_params", "risk", "mode",
        )])

    def request_approval(self, incident_id: int, timeout_s: float = 600) -> int:
        with self.tx() as c:
            c.execute("BEGIN IMMEDIATE")
            existing = self.pending_approval(incident_id)
            if existing:
                return existing["id"]
            now = self.clock.now()
            c.execute("INSERT INTO approvals(incident_id, requested_at) VALUES (?,?)", (incident_id, now))
            aid = int(c.lastrowid or 0)
            c.execute("INSERT INTO approval_scope VALUES (?,?,?)",
                      (aid, now + timeout_s, self._proposal(incident_id)))
            return aid

    def authorized(self, incident_id: int) -> bool:
        app = self.latest_approval(incident_id)
        if not app or app["decision"] != "APPROVED":
            return False
        scope = self.one("SELECT * FROM approval_scope WHERE approval_id=?", (app["id"],))
        return bool(scope and app["requested_at"] <= app["decided_at"] <= self.clock.now()
                    < scope["expires_at"] and scope["proposal"] == self._proposal(incident_id))

    def pending_approval(self, incident_id: int) -> dict | None:
        return self.one(
            "SELECT * FROM approvals WHERE incident_id = ? AND decision = 'PENDING' ORDER BY id DESC LIMIT 1",
            (incident_id,),
        )

    def latest_approval(self, incident_id: int) -> dict | None:
        return self.one(
            "SELECT * FROM approvals WHERE incident_id = ? ORDER BY id DESC LIMIT 1", (incident_id,)
        )

    def decide_approval(self, incident_id: int, decision: str, decided_by: str, channel: str) -> bool:
        """Record an operator decision. Returns False if nothing was pending."""
        if decision not in ("APPROVED", "REJECTED", "EXPIRED") or not decided_by.strip():
            return False
        requested = decision
        with self.tx() as c:
            c.execute("BEGIN IMMEDIATE")
            app = self.pending_approval(incident_id)
            if not app:
                return False
            scope = self.one("SELECT * FROM approval_scope WHERE approval_id=?", (app["id"],))
            now = self.clock.now()
            if (not scope or not app["requested_at"] <= now < scope["expires_at"]
                    or scope["proposal"] != self._proposal(incident_id)):
                decision, decided_by, channel = "EXPIRED", "invalid or stale request", "engine"
            c.execute(
                "UPDATE approvals SET decision = ?, decided_at = ?, decided_by = ?, channel = ? "
                "WHERE incident_id = ? AND decision = 'PENDING'",
                (decision, now, decided_by, channel, incident_id),
            )
            changed = c.rowcount > 0
        if changed:
            self.audit("approval", "OPERATOR" if decision != "EXPIRED" else "ENGINE",
                       decision.lower(), incident_id=incident_id,
                       detail={"by": decided_by, "channel": channel})
        return changed and requested == decision

    # ── outbox (Discord) ─────────────────────────────────────────────────
    def enqueue(self, kind: str, incident_id: int | None, payload: dict) -> int:
        with self.tx() as c:
            c.execute(
                "INSERT INTO outbox(created_at, kind, incident_id, payload) VALUES (?,?,?,?)",
                (self.clock.now(), kind, incident_id, json.dumps(payload, default=str)),
            )
            return int(c.lastrowid or 0)

    def unsent(self, limit: int = 20) -> list[dict]:
        return self.query("SELECT * FROM outbox WHERE sent_at IS NULL ORDER BY id LIMIT ?", (limit,))

    def mark_sent(self, outbox_id: int, channel_ref: str | None = None) -> None:
        with self.tx() as c:
            c.execute("UPDATE outbox SET sent_at = ?, channel_ref = ? WHERE id = ?",
                      (self.clock.now(), channel_ref, outbox_id))

    # ── evaluation ───────────────────────────────────────────────────────
    def add_eval_result(self, **row: Any) -> None:
        row.setdefault("created_at", self.clock.now())
        cols = ", ".join(row)
        marks = ", ".join("?" * len(row))
        with self.tx() as c:
            c.execute(f"INSERT INTO eval_results({cols}) VALUES ({marks})", tuple(row.values()))
