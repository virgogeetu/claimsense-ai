"""Persistence: append-only audit, recommendations, adjuster actions, retrievals.

Two backends with the same tables and rules (ADR-008, ADR-015):
- SQLite (`Database`) for local runs and tests;
- PostgreSQL (`PostgresDatabase`) on RDS in AWS, where the API and the door run as separate tasks.
`open_database(settings)` picks one from the settings.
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
CREATE TABLE IF NOT EXISTS request_metrics (
  at TEXT NOT NULL, service TEXT NOT NULL, method TEXT NOT NULL, route TEXT NOT NULL,
  status INTEGER NOT NULL, duration_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS request_metrics_at ON request_metrics (at);
"""

_PG_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS audit (
      seq BIGSERIAL PRIMARY KEY,
      audit_id TEXT NOT NULL UNIQUE, request_id TEXT NOT NULL, at TEXT NOT NULL,
      service TEXT NOT NULL, user_id TEXT, action TEXT NOT NULL, resource TEXT NOT NULL,
      decision TEXT NOT NULL CHECK (decision IN ('ALLOW','DENY')), reason TEXT,
      detail TEXT, prev_hash TEXT NOT NULL, row_hash TEXT NOT NULL,
      UNIQUE (request_id, action, resource))""",
    """CREATE OR REPLACE FUNCTION audit_append_only() RETURNS trigger LANGUAGE plpgsql AS
       $$ BEGIN RAISE EXCEPTION 'audit is append-only'; END $$""",
    "DROP TRIGGER IF EXISTS audit_no_change ON audit",
    """CREATE TRIGGER audit_no_change BEFORE UPDATE OR DELETE ON audit
       FOR EACH ROW EXECUTE FUNCTION audit_append_only()""",
    """CREATE TABLE IF NOT EXISTS recommendations (
      recommendation_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
      claim_number TEXT NOT NULL, response_json TEXT NOT NULL, created_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS actions (
      recommendation_id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
      request_hash TEXT NOT NULL, response_json TEXT NOT NULL, created_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS retrievals (
      retrieval_id TEXT PRIMARY KEY, claim_number TEXT NOT NULL, user_id TEXT NOT NULL,
      query TEXT NOT NULL, clause_ids TEXT NOT NULL, at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS request_metrics (
      at TEXT NOT NULL, service TEXT NOT NULL, method TEXT NOT NULL, route TEXT NOT NULL,
      status INTEGER NOT NULL, duration_ms INTEGER NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS request_metrics_at ON request_metrics (at)",
]
_PG_LOCK_SCHEMA, _PG_LOCK_AUDIT = 715001, 715002  # advisory-lock keys shared by the API and door tasks


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_hash(prev_hash: str, row: list) -> str:
    return hashlib.sha256((prev_hash + json.dumps(row)).encode()).hexdigest()


class Database:
    """SQLite backend (local runs and tests)."""

    _param = "?"

    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL") if str(path) != ":memory:" else None
        self._conn.executescript(_SCHEMA)
        self._lock = threading.Lock()

    def _execute(self, sql: str, params: tuple = ()):
        return self._conn.execute(sql.replace("%s", self._param), params)

    def _rows(self, sql: str, params: tuple = ()) -> list[dict]:
        cur = self._execute(sql, params)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def _one(self, sql: str, params: tuple = ()):
        return self._execute(sql, params).fetchone()

    # ---- audit -------------------------------------------------------------------
    def audit(self, *, service: str, request_id: str, user_id: str | None, action: str, resource: str,
              decision: str, reason: str | None = None, detail: dict | None = None) -> None:
        with self._lock:
            prev = self._one("SELECT row_hash FROM audit ORDER BY seq DESC LIMIT 1")
            self._insert_audit(prev[0] if prev else "0" * 64, service, request_id, user_id, action, resource,
                               decision, reason, detail)

    def _insert_audit(self, prev_hash, service, request_id, user_id, action, resource, decision, reason, detail):
        row = [str(uuid.uuid4()), request_id, now_iso(), service, user_id, action, resource, decision, reason,
               json.dumps(detail or {}, sort_keys=True)]
        self._execute(
            "INSERT INTO audit (audit_id, request_id, at, service, user_id, action, resource, decision, reason, detail,"
            " prev_hash, row_hash) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
            " ON CONFLICT (request_id, action, resource) DO NOTHING", tuple(row + [prev_hash, _row_hash(prev_hash, row)]))

    def audit_rows(self, request_id: str | None = None) -> list[dict]:
        if request_id:
            return self._rows("SELECT * FROM audit WHERE request_id = %s ORDER BY seq", (request_id,))
        return self._rows("SELECT * FROM audit ORDER BY seq")

    # ---- retrievals --------------------------------------------------------------
    def log_retrieval(self, retrieval_id: str, claim_number: str, user_id: str, query: str, clause_ids: list[str]) -> None:
        self._execute("INSERT INTO retrievals VALUES (%s,%s,%s,%s,%s,%s)",
                      (retrieval_id, claim_number, user_id, query, json.dumps(clause_ids), now_iso()))

    # ---- request metrics (operational dashboard, ADR-016) --------------------------
    def record_request(self, *, service: str, method: str, route: str, status: int, duration_ms: int) -> None:
        self._execute("INSERT INTO request_metrics VALUES (%s,%s,%s,%s,%s,%s)",
                      (now_iso(), service, method, route, status, duration_ms))

    def request_metrics(self, since_iso: str) -> list[dict]:
        return self._rows("SELECT * FROM request_metrics WHERE at >= %s ORDER BY at", (since_iso,))

    # ---- recommendations and actions (idempotent writes, ADR-009) -----------------
    def get_recommendation_by_key(self, key: str) -> dict | None:
        r = self._one("SELECT response_json FROM recommendations WHERE idempotency_key = %s", (key,))
        return json.loads(r[0]) if r else None

    def get_recommendation(self, recommendation_id: str) -> dict | None:
        r = self._one("SELECT response_json FROM recommendations WHERE recommendation_id = %s", (recommendation_id,))
        return json.loads(r[0]) if r else None

    def save_recommendation(self, key: str, response: dict) -> dict:
        with self._lock:
            existing = self.get_recommendation_by_key(key)
            if existing and existing.get("outcome_origin") == "fallback":
                # An earlier fallback under this key (older builds cached them): move it aside, keep it for audit.
                self._execute("UPDATE recommendations SET idempotency_key = %s WHERE idempotency_key = %s",
                              (f"superseded-fallback:{existing['recommendation_id']}", key))
                existing = None
            if existing:
                return existing
            self._execute("INSERT INTO recommendations VALUES (%s,%s,%s,%s,%s)",
                          (response["recommendation_id"], key, response["claim_number"], json.dumps(response), now_iso()))
            return response

    def get_action(self, *, recommendation_id: str | None = None, idempotency_key: str | None = None) -> dict | None:
        col, val = ("recommendation_id", recommendation_id) if recommendation_id else ("idempotency_key", idempotency_key)
        r = self._one(f"SELECT idempotency_key, request_hash, response_json FROM actions WHERE {col} = %s", (val,))
        return {"idempotency_key": r[0], "request_hash": r[1], "response": json.loads(r[2])} if r else None

    def save_action(self, recommendation_id: str, key: str, request_hash: str, response: dict) -> None:
        self._execute("INSERT INTO actions VALUES (%s,%s,%s,%s,%s)",
                      (recommendation_id, key, request_hash, json.dumps(response), now_iso()))


class PostgresDatabase(Database):
    """PostgreSQL backend (RDS). Same tables; the audit table is append-only by trigger, and the hash chain is
    kept intact across the API and door tasks by an advisory lock taken for each audit insert."""

    _param = "%s"

    def __init__(self, conninfo: str):
        import psycopg  # imported here so local runs don't need the driver

        self._conn = psycopg.connect(conninfo, autocommit=True)
        self._lock = threading.Lock()
        with self._lock, self._conn.transaction():
            self._conn.execute("SELECT pg_advisory_xact_lock(%s)", (_PG_LOCK_SCHEMA,))
            for stmt in _PG_SCHEMA:
                self._conn.execute(stmt)

    def _execute(self, sql: str, params: tuple = ()):
        return self._conn.execute(sql, params)

    def audit(self, *, service: str, request_id: str, user_id: str | None, action: str, resource: str,
              decision: str, reason: str | None = None, detail: dict | None = None) -> None:
        with self._lock, self._conn.transaction():
            self._conn.execute("SELECT pg_advisory_xact_lock(%s)", (_PG_LOCK_AUDIT,))
            prev = self._one("SELECT row_hash FROM audit ORDER BY seq DESC LIMIT 1")
            self._insert_audit(prev[0] if prev else "0" * 64, service, request_id, user_id, action, resource,
                               decision, reason, detail)

    def save_recommendation(self, key: str, response: dict) -> dict:
        with self._conn.transaction():
            return super().save_recommendation(key, response)


def verify_audit_chain(rows: list[dict]) -> bool:
    """Recompute the hash chain: True when no row was altered, removed or inserted out of order."""
    prev = "0" * 64
    for r in rows:
        row = [r["audit_id"], r["request_id"], r["at"], r["service"], r["user_id"], r["action"], r["resource"],
               r["decision"], r["reason"], r["detail"]]
        if r["prev_hash"] != prev or r["row_hash"] != _row_hash(prev, row):
            return False
        prev = r["row_hash"]
    return True


def open_database(settings) -> Database:
    """PostgreSQL when a database URL is configured (AWS), otherwise SQLite at settings.db_path (local)."""
    url = settings.database_url
    return PostgresDatabase(url) if url else Database(settings.db_path)
