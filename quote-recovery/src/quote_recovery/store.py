"""Durable state: event dedupe, job queue, per-deal locks, correlation records,
conversation history, audit trail, suppression list, exception queue.

SQLite (WAL) is used so a single container can run the webhook and the worker.
Every method is a short transaction, so moving to Postgres is a driver swap.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any, Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS inbound_events (
    provider_message_id TEXT PRIMARY KEY,
    event TEXT NOT NULL,
    received_at REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued'
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    attempts INTEGER NOT NULL DEFAULT 0,
    next_run_at REAL NOT NULL,
    leased_until REAL,
    last_error TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_ready ON jobs(status, next_run_at);
CREATE TABLE IF NOT EXISTS deal_locks (
    deal_id TEXT PRIMARY KEY,
    holder TEXT NOT NULL,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS research_runs (
    run_id TEXT PRIMARY KEY,
    deal_id TEXT NOT NULL,
    started_at REAL NOT NULL,
    completed_at REAL,
    status TEXT NOT NULL,
    sources TEXT,
    outcome TEXT
);
CREATE TABLE IF NOT EXISTS correlations (
    id TEXT PRIMARY KEY,
    deal_id TEXT NOT NULL,
    contact_id TEXT NOT NULL,
    phone TEXT NOT NULL,
    requested_fields TEXT NOT NULL,
    request_fingerprint TEXT NOT NULL,
    run_id TEXT NOT NULL,
    released_at REAL NOT NULL,
    outbound_message_id TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    release_stage TEXT
);
CREATE INDEX IF NOT EXISTS corr_phone ON correlations(phone, status);
CREATE INDEX IF NOT EXISTS corr_deal ON correlations(deal_id, status);
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    correlation_id TEXT,
    provider_message_id TEXT,
    direction TEXT NOT NULL,
    phone TEXT NOT NULL,
    body TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS msg_corr ON messages(correlation_id, created_at);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    deal_id TEXT,
    message_id TEXT,
    run_id TEXT,
    property TEXT,
    original_value TEXT,
    new_value TEXT,
    evidence TEXT,
    source TEXT,
    review_status TEXT,
    mode TEXT
);
CREATE TABLE IF NOT EXISTS suppressions (
    phone TEXT PRIMARY KEY,
    reason TEXT NOT NULL,
    source_message_id TEXT,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS exceptions (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    deal_id TEXT,
    phone_hash TEXT,
    message_id TEXT,
    detail TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS customer_unknown_fields (
    deal_id TEXT NOT NULL,
    field TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (deal_id, field)
);
CREATE TABLE IF NOT EXISTS notices (
    id TEXT PRIMARY KEY,
    deal_id TEXT NOT NULL,
    contact_id TEXT NOT NULL,
    phone TEXT NOT NULL,
    kind TEXT NOT NULL,
    released_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS notice_phone ON notices(phone, released_at);
CREATE TABLE IF NOT EXISTS call_ins (
    call_id TEXT PRIMARY KEY,
    phone TEXT NOT NULL,
    started_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS call_in_phone ON call_ins(phone);
CREATE TABLE IF NOT EXISTS once_keys (
    key TEXT PRIMARY KEY,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS dry_run_writes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    operation TEXT NOT NULL,
    object_type TEXT,
    object_id TEXT,
    payload TEXT
);
"""


class Store:
    def __init__(self, path: str = ":memory:"):
        self.path = path
        self._local = threading.local()
        self._mem_conn: sqlite3.Connection | None = None
        if path == ":memory:":
            self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
            self._mem_conn.row_factory = sqlite3.Row
        self._mem_lock = threading.RLock()
        with self._mem_lock:
            self._conn().executescript(SCHEMA)

    # ------------------------------------------------------------------ plumbing
    def _conn(self) -> sqlite3.Connection:
        if self._mem_conn is not None:
            return self._mem_conn
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=30, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=30000")
            self._local.conn = conn
        return conn

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._mem_lock:
            conn = self._conn()
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise

    def _q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._mem_lock:
            return list(self._conn().execute(sql, args))

    # ------------------------------------------------------------------ dedupe
    def record_inbound_event(self, provider_message_id: str, event: str) -> bool:
        """True if this is the first time we see the id (i.e. not a duplicate)."""
        with self._tx() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO inbound_events(provider_message_id, event, received_at) VALUES (?,?,?)",
                (provider_message_id, event, time.time()),
            )
            return cur.rowcount == 1

    def set_event_status(self, provider_message_id: str, status: str) -> None:
        with self._tx() as c:
            c.execute("UPDATE inbound_events SET status=? WHERE provider_message_id=?", (status, provider_message_id))

    # ------------------------------------------------------------------ queue
    def enqueue(self, kind: str, payload: dict[str, Any], delay: float = 0) -> str:
        jid = str(uuid.uuid4())
        now = time.time()
        with self._tx() as c:
            c.execute(
                "INSERT INTO jobs(id, kind, payload, next_run_at, created_at) VALUES (?,?,?,?,?)",
                (jid, kind, json.dumps(payload), now + delay, now),
            )
        return jid

    def claim_job(self, lease_seconds: int = 120) -> dict[str, Any] | None:
        now = time.time()
        with self._tx() as c:
            row = c.execute(
                "SELECT * FROM jobs WHERE (status='queued' AND next_run_at<=?) "
                "OR (status='running' AND leased_until<?) ORDER BY next_run_at LIMIT 1",
                (now, now),
            ).fetchone()
            if not row:
                return None
            c.execute(
                "UPDATE jobs SET status='running', attempts=attempts+1, leased_until=? WHERE id=?",
                (now + lease_seconds, row["id"]),
            )
            job = dict(row)
            job["attempts"] += 1
            job["payload"] = json.loads(job["payload"])
            return job

    def complete_job(self, job_id: str) -> None:
        with self._tx() as c:
            c.execute("UPDATE jobs SET status='done', leased_until=NULL WHERE id=?", (job_id,))

    def retry_job(self, job_id: str, error: str, delay: float) -> None:
        with self._tx() as c:
            c.execute(
                "UPDATE jobs SET status='queued', next_run_at=?, leased_until=NULL, last_error=? WHERE id=?",
                (time.time() + delay, error[:500], job_id),
            )

    def fail_job(self, job_id: str, error: str) -> None:
        with self._tx() as c:
            c.execute("UPDATE jobs SET status='failed', leased_until=NULL, last_error=? WHERE id=?",
                      (error[:500], job_id))

    def jobs(self, status: str | None = None) -> list[dict[str, Any]]:
        rows = self._q("SELECT * FROM jobs" + (" WHERE status=?" if status else ""), (status,) if status else ())
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ locks
    def acquire_lock(self, deal_id: str, holder: str, ttl: int) -> bool:
        now = time.time()
        with self._tx() as c:
            row = c.execute("SELECT holder, expires_at FROM deal_locks WHERE deal_id=?", (deal_id,)).fetchone()
            if row and row["expires_at"] > now and row["holder"] != holder:
                return False
            c.execute("INSERT OR REPLACE INTO deal_locks(deal_id, holder, expires_at) VALUES (?,?,?)",
                      (deal_id, holder, now + ttl))
            return True

    def release_lock(self, deal_id: str, holder: str) -> None:
        with self._tx() as c:
            c.execute("DELETE FROM deal_locks WHERE deal_id=? AND holder=?", (deal_id, holder))

    @contextmanager
    def deal_lock(self, deal_id: str, ttl: int) -> Iterator[bool]:
        holder = str(uuid.uuid4())
        ok = self.acquire_lock(deal_id, holder, ttl)
        try:
            yield ok
        finally:
            if ok:
                self.release_lock(deal_id, holder)

    # ------------------------------------------------------------------ research runs
    def start_research(self, deal_id: str) -> str:
        run_id = "rr_" + uuid.uuid4().hex
        with self._tx() as c:
            c.execute("INSERT INTO research_runs(run_id, deal_id, started_at, status) VALUES (?,?,?,?)",
                      (run_id, deal_id, time.time(), "running"))
        return run_id

    def finish_research(self, run_id: str, status: str, sources: list[dict], outcome: str) -> None:
        with self._tx() as c:
            c.execute("UPDATE research_runs SET completed_at=?, status=?, sources=?, outcome=? WHERE run_id=?",
                      (time.time(), status, json.dumps(sources), outcome, run_id))

    def latest_research_run(self, deal_id: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM research_runs WHERE deal_id=? ORDER BY started_at DESC LIMIT 1", (deal_id,))
        return dict(rows[0]) if rows else None

    def research_run(self, run_id: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM research_runs WHERE run_id=?", (run_id,))
        return dict(rows[0]) if rows else None

    # ------------------------------------------------------------------ correlations
    def create_correlation(self, *, deal_id: str, contact_id: str, phone: str, requested_fields: list[str],
                           fingerprint: str, run_id: str, release_stage: str | None = None) -> str:
        cid = "corr_" + uuid.uuid4().hex
        with self._tx() as c:
            c.execute(
                "INSERT INTO correlations(id, deal_id, contact_id, phone, requested_fields, request_fingerprint, "
                "run_id, released_at, release_stage) VALUES (?,?,?,?,?,?,?,?,?)",
                (cid, deal_id, contact_id, phone, json.dumps(requested_fields), fingerprint, run_id, time.time(),
                 release_stage),
            )
        return cid

    def open_correlations_for_phone(self, phone: str, window_days: int) -> list[dict[str, Any]]:
        since = time.time() - window_days * 86400
        rows = self._q("SELECT * FROM correlations WHERE phone=? AND status IN ('open','replied','stage_changed') AND released_at>=? "
                       "ORDER BY released_at DESC", (phone, since))
        return [self._corr(r) for r in rows]

    def correlations_for_deal(self, deal_id: str) -> list[dict[str, Any]]:
        rows = self._q("SELECT * FROM correlations WHERE deal_id=? ORDER BY released_at DESC", (deal_id,))
        return [self._corr(r) for r in rows]

    def awaiting_reply_correlations(self) -> list[dict[str, Any]]:
        """Requests sent (or about to be) with no reply yet: the only ones a reminder could follow."""
        return [self._corr(r) for r in self._q("SELECT * FROM correlations WHERE status='open' ORDER BY released_at")]

    def set_correlation_status(self, cid: str, status: str) -> None:
        with self._tx() as c:
            c.execute("UPDATE correlations SET status=? WHERE id=?", (status, cid))

    def close_correlations_for_phone(self, phone: str, status: str) -> list[dict[str, Any]]:
        rows = self.open_correlations_for_phone(phone, window_days=3650)
        with self._tx() as c:
            c.execute("UPDATE correlations SET status=? WHERE phone=? AND status IN ('open','replied','stage_changed')", (status, phone))
        return rows

    # ------------------------------------------------------------------ call-in consent
    def record_call_in(self, call_id: str, phone: str, started_at: float) -> None:
        with self._tx() as c:
            c.execute("INSERT OR IGNORE INTO call_ins(call_id, phone, started_at) VALUES (?,?,?)",
                      (call_id, phone, started_at))

    def latest_call_in(self, phone: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM call_ins WHERE phone=? ORDER BY started_at DESC LIMIT 1", (phone,))
        return dict(rows[0]) if rows else None

    # ------------------------------------------------------------------ notices (one-way texts)
    def add_notice(self, *, deal_id: str, contact_id: str, phone: str, kind: str) -> str:
        nid = "ntc_" + uuid.uuid4().hex
        with self._tx() as c:
            c.execute("INSERT INTO notices(id, deal_id, contact_id, phone, kind, released_at) VALUES (?,?,?,?,?,?)",
                      (nid, deal_id, contact_id, phone, kind, time.time()))
        return nid

    def recent_notices_for_phone(self, phone: str, window_days: int) -> list[dict[str, Any]]:
        since = time.time() - window_days * 86400
        return [dict(r) for r in self._q("SELECT * FROM notices WHERE phone=? AND released_at>=? "
                                         "ORDER BY released_at DESC", (phone, since))]

    def attach_outbound_message(self, phone: str, provider_message_id: str, within_seconds: int = 3600) -> str | None:
        since = time.time() - within_seconds
        rows = self._q("SELECT id FROM correlations WHERE phone=? AND status='open' AND outbound_message_id IS NULL "
                       "AND released_at>=? ORDER BY released_at DESC", (phone, since))
        if len(rows) != 1:
            return None
        with self._tx() as c:
            c.execute("UPDATE correlations SET outbound_message_id=? WHERE id=?", (provider_message_id, rows[0]["id"]))
        return rows[0]["id"]

    @staticmethod
    def _corr(r: sqlite3.Row) -> dict[str, Any]:
        d = dict(r)
        d["requested_fields"] = json.loads(d["requested_fields"])
        return d

    # ------------------------------------------------------------------ messages
    def add_message(self, *, correlation_id: str | None, provider_message_id: str | None, direction: str,
                    phone: str, body: str | None) -> str:
        mid = "m_" + uuid.uuid4().hex
        with self._tx() as c:
            if provider_message_id:
                row = c.execute("SELECT id FROM messages WHERE provider_message_id=? AND direction=? "
                                "AND correlation_id IS ?", (provider_message_id, direction, correlation_id)).fetchone()
                if row:  # retried job: keep conversation history free of duplicates
                    return row["id"]
            c.execute("INSERT INTO messages(id, correlation_id, provider_message_id, direction, phone, body, created_at) "
                      "VALUES (?,?,?,?,?,?,?)",
                      (mid, correlation_id, provider_message_id, direction, phone, body, time.time()))
        return mid

    def conversation(self, correlation_id: str, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._q("SELECT direction, body, provider_message_id, created_at FROM messages WHERE correlation_id=? "
                       "ORDER BY created_at ASC", (correlation_id,))
        return [dict(r) for r in rows][-limit:]

    # ------------------------------------------------------------------ audit
    def audit(self, *, deal_id: str | None, prop: str | None, original: Any = None, new: Any = None,
              evidence: str | None = None, source: str, review_status: str, message_id: str | None = None,
              run_id: str | None = None, mode: str = "") -> None:
        with self._tx() as c:
            c.execute(
                "INSERT INTO audit(ts, deal_id, message_id, run_id, property, original_value, new_value, evidence, "
                "source, review_status, mode) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (time.time(), deal_id, message_id, run_id, prop,
                 None if original is None else str(original), None if new is None else str(new),
                 evidence, source, review_status, mode),
            )

    def audit_rows(self, deal_id: str | None = None) -> list[dict[str, Any]]:
        if deal_id:
            return [dict(r) for r in self._q("SELECT * FROM audit WHERE deal_id=? ORDER BY id", (deal_id,))]
        return [dict(r) for r in self._q("SELECT * FROM audit ORDER BY id")]

    # ------------------------------------------------------------------ suppression
    def suppress(self, phone: str, reason: str, source_message_id: str | None) -> None:
        with self._tx() as c:
            c.execute("INSERT OR REPLACE INTO suppressions(phone, reason, source_message_id, created_at) VALUES (?,?,?,?)",
                      (phone, reason, source_message_id, time.time()))

    def is_suppressed(self, phone: str | None) -> bool:
        if not phone:
            return True
        return bool(self._q("SELECT 1 FROM suppressions WHERE phone=?", (phone,)))

    # ------------------------------------------------------------------ exceptions
    def add_exception(self, kind: str, *, deal_id: str | None = None, phone_hash: str | None = None,
                      message_id: str | None = None, detail: str = "") -> str:
        eid = "ex_" + uuid.uuid4().hex
        with self._tx() as c:
            c.execute("INSERT INTO exceptions(id, kind, deal_id, phone_hash, message_id, detail, created_at) "
                      "VALUES (?,?,?,?,?,?,?)", (eid, kind, deal_id, phone_hash, message_id, detail[:2000], time.time()))
        return eid

    def exceptions(self, status: str = "open") -> list[dict[str, Any]]:
        return [dict(r) for r in self._q("SELECT * FROM exceptions WHERE status=? ORDER BY created_at", (status,))]

    # ------------------------------------------------------------------ unknown-to-customer fields
    def mark_customer_unknown(self, deal_id: str, fields: list[str]) -> None:
        with self._tx() as c:
            for f in fields:
                c.execute("INSERT OR IGNORE INTO customer_unknown_fields(deal_id, field, created_at) VALUES (?,?,?)",
                          (deal_id, f, time.time()))

    def customer_unknown(self, deal_id: str) -> set[str]:
        return {r["field"] for r in self._q("SELECT field FROM customer_unknown_fields WHERE deal_id=?", (deal_id,))}

    # ------------------------------------------------------------------ idempotency keys
    def once_seen(self, key: str) -> bool:
        """True if once(key) was already called (does not record anything)."""
        return bool(self._q("SELECT 1 FROM once_keys WHERE key=?", (key,)))

    def once(self, key: str) -> bool:
        """True the first time a key is seen (prevents duplicate tasks / notes)."""
        with self._tx() as c:
            return c.execute("INSERT OR IGNORE INTO once_keys(key, created_at) VALUES (?,?)",
                             (key, time.time())).rowcount == 1

    # ------------------------------------------------------------------ dry run
    def record_dry_run_write(self, operation: str, object_type: str, object_id: str | None, payload: Any) -> None:
        with self._tx() as c:
            c.execute("INSERT INTO dry_run_writes(ts, operation, object_type, object_id, payload) VALUES (?,?,?,?,?)",
                      (time.time(), operation, object_type, object_id, json.dumps(payload, default=str)))

    def dry_run_writes(self) -> list[dict[str, Any]]:
        out = []
        for r in self._q("SELECT * FROM dry_run_writes ORDER BY id"):
            d = dict(r)
            d["payload"] = json.loads(d["payload"])
            out.append(d)
        return out
