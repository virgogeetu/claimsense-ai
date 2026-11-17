"""Local persistence (SQLite): append-only audit, recommendations, adjuster actions, retrievals.

RDS PostgreSQL replaces this in AWS (ADR-008); the tables and rules are the same.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  audit_id TEXT NOT NULL UNIQUE, request_id TEXT NOT NULL, at TEXT NOT NULL,
  service TEXT NOT NULL, user_id TEXT, action TEXT NOT NULL, resource TEXT NOT NULL,
  decision TEXT NOT NULL CHECK (decision IN ('ALLOW','DENY')), reason TEXT,
  detail TEXT, prev_hash TEXT NOT NULL, row_hash TEXT NOT NULL,
  UNIQUE (request_id, action, resource)
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT, 'audit is append-only'); END;
CREATE TABLE IF NOT EXISTS recommendations (
  recommendation_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
  claim_number TEXT NOT NULL, response_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS actions (
  recommendation_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
  request_hash TEXT NOT NULL, response_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS retrievals (
  retrieval_id TEXT PRIMARY KEY, claim_number TEXT NOT NULL, user_id TEXT NOT NULL,
  query TEXT NOT NULL, clause_ids TEXT NOT NULL, at TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL") if str(path) != ":memory:" else None
        self._conn.executescript(_SCHEMA)
        self._lock = threading.Lock()

    # ---- audit -------------------------------------------------------------------
    def audit(self, *, service: str, request_id: str, user_id: str | None, action: str, resource: str,
              decision: str, reason: str | None = None, detail: dict | None = None) -> None:
        with self._lock:
            prev = self._conn.execute("SELECT row_hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
            prev_hash = prev[0] if prev else "0" * 64
            row = [str(uuid.uuid4()), request_id, now_iso(), service, user_id, action, resource, decision, reason,
                   json.dumps(detail or {}, sort_keys=True)]
            row_hash = hashlib.sha256((prev_hash + json.dumps(row)).encode()).hexdigest()
            self._conn.execute(
                "INSERT OR IGNORE INTO audit (audit_id, request_id, at, service, user_id, action, resource, decision,"
                " reason, detail, prev_hash, row_hash) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", row + [prev_hash, row_hash])

    def audit_rows(self, request_id: str | None = None) -> list[dict]:
        cur = self._conn.execute(
            "SELECT * FROM audit" + (" WHERE request_id = ?" if request_id else "") + " ORDER BY seq",
            (request_id,) if request_id else ())
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    # ---- retrievals --------------------------------------------------------------
    def log_retrieval(self, retrieval_id: str, claim_number: str, user_id: str, query: str, clause_ids: list[str]) -> None:
        self._conn.execute("INSERT INTO retrievals VALUES (?,?,?,?,?,?)",
                           (retrieval_id, claim_number, user_id, query, json.dumps(clause_ids), now_iso()))

    # ---- recommendations and actions (idempotent writes, ADR-009) -----------------
    def get_recommendation_by_key(self, key: str) -> dict | None:
        r = self._conn.execute("SELECT response_json FROM recommendations WHERE idempotency_key = ?", (key,)).fetchone()
        return json.loads(r[0]) if r else None

    def get_recommendation(self, recommendation_id: str) -> dict | None:
        r = self._conn.execute("SELECT response_json FROM recommendations WHERE recommendation_id = ?",
                               (recommendation_id,)).fetchone()
        return json.loads(r[0]) if r else None

    def save_recommendation(self, key: str, response: dict) -> dict:
        with self._lock:
            existing = self.get_recommendation_by_key(key)
            if existing and existing.get("outcome_origin") == "fallback":
                # An earlier fallback under this key (older builds cached them): move it aside, keep it for audit.
                self._conn.execute("UPDATE recommendations SET idempotency_key = ? WHERE idempotency_key = ?",
                                   (f"superseded-fallback:{existing['recommendation_id']}", key))
                existing = None
            if existing:
                return existing
            self._conn.execute("INSERT INTO recommendations VALUES (?,?,?,?,?)",
                               (response["recommendation_id"], key, response["claim_number"], json.dumps(response), now_iso()))
            return response

    def get_action(self, *, recommendation_id: str | None = None, idempotency_key: str | None = None) -> dict | None:
        col, val = ("recommendation_id", recommendation_id) if recommendation_id else ("idempotency_key", idempotency_key)
        r = self._conn.execute(f"SELECT idempotency_key, request_hash, response_json FROM actions WHERE {col} = ?",
                               (val,)).fetchone()
        return {"idempotency_key": r[0], "request_hash": r[1], "response": json.loads(r[2])} if r else None

    def save_action(self, recommendation_id: str, key: str, request_hash: str, response: dict) -> None:
        self._conn.execute("INSERT INTO actions VALUES (?,?,?,?,?)",
                           (recommendation_id, key, request_hash, json.dumps(response), now_iso()))
