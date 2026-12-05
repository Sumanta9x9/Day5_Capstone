"""TelemetryStore: SQLite stand-in for **Azure Monitor / Cosmos DB telemetry container**.

One row per query trace (structured JSON) plus an incidents table used by the SRE/RCA agents.
"""
from __future__ import annotations

import json
import queue
import sqlite3
import threading
import time
import uuid
from pathlib import Path

from ..config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS traces(
  id TEXT PRIMARY KEY, ts REAL, tenant_id TEXT, ok INTEGER, cache_hit INTEGER,
  latency_ms REAL, payload TEXT);
CREATE INDEX IF NOT EXISTS ix_traces_ts ON traces(ts);
CREATE TABLE IF NOT EXISTS incidents(
  id TEXT PRIMARY KEY, ts REAL, kind TEXT, severity TEXT, status TEXT, payload TEXT);
CREATE TABLE IF NOT EXISTS kpi_snapshots(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, source TEXT, payload TEXT);
CREATE TABLE IF NOT EXISTS handoffs(
  id TEXT PRIMARY KEY, ts REAL, incident_id TEXT, from_agent TEXT, to_agent TEXT, payload TEXT);
"""


class TelemetryStore:
    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path or settings.telemetry_db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(SCHEMA)
        # Trace writes are batched on one writer thread (one commit per batch instead of one per request). Reads call
        # flush() first, so a reader always sees every trace added before the read. A hard crash can lose the last few ms.
        self._q: queue.SimpleQueue = queue.SimpleQueue()
        threading.Thread(target=self._drain, daemon=True, name="telemetry-writer").start()

    # ----- traces -----
    def add_trace(self, trace: dict) -> str:
        tid = trace.get("trace_id") or uuid.uuid4().hex[:12]
        trace["trace_id"] = tid
        self._q.put((tid, trace.get("ts", time.time()), trace.get("tenant_id", ""), int(trace.get("ok", True)),
                     int(trace.get("cache_hit", False)), float(trace.get("latency_ms", 0.0)), json.dumps(trace)))
        return tid

    def _drain(self) -> None:
        while True:
            item = self._q.get()
            batch, waiters = [], []
            while True:
                (waiters if isinstance(item, threading.Event) else batch).append(item)
                if len(batch) >= 500:
                    break
                try:
                    item = self._q.get_nowait()
                except queue.Empty:
                    break
            try:
                if batch:
                    with self._lock:
                        self._conn.executemany("INSERT OR REPLACE INTO traces VALUES(?,?,?,?,?,?,?)", batch)
                        self._conn.commit()
            finally:
                for w in waiters:
                    w.set()

    def flush(self, timeout: float = 5.0) -> None:
        ev = threading.Event()
        self._q.put(ev)
        ev.wait(timeout)

    def recent_traces(self, n: int = 50) -> list[dict]:
        self.flush()
        with self._lock:
            rows = self._conn.execute("SELECT payload FROM traces ORDER BY ts DESC LIMIT ?", (n,)).fetchall()
        return [json.loads(r["payload"]) for r in rows]

    def trace_count(self) -> int:
        self.flush()
        with self._lock:
            return self._conn.execute("SELECT COUNT(*) c FROM traces").fetchone()["c"]

    # ----- ground-truth KPI snapshots (offline eval / red-team results ingested into telemetry) -----
    def add_snapshot(self, source: str, payload: dict) -> None:
        with self._lock:
            self._conn.execute("INSERT INTO kpi_snapshots(ts, source, payload) VALUES(?,?,?)", (time.time(), source, json.dumps(payload)))
            self._conn.commit()

    def latest_snapshot(self, source: str) -> dict | None:
        with self._lock:
            r = self._conn.execute("SELECT ts, payload FROM kpi_snapshots WHERE source=? ORDER BY id DESC LIMIT 1", (source,)).fetchone()
        return {"ts": r["ts"], **json.loads(r["payload"])} if r else None

    # ----- incidents / handoffs -----
    def add_incident(self, kind: str, severity: str, payload: dict, status: str = "open") -> str:
        iid = "INC-" + uuid.uuid4().hex[:8]
        with self._lock:
            self._conn.execute("INSERT INTO incidents VALUES(?,?,?,?,?,?)",
                               (iid, time.time(), kind, severity, status, json.dumps(payload)))
            self._conn.commit()
        return iid

    def update_incident(self, iid: str, status: str | None = None, payload_patch: dict | None = None) -> None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM incidents WHERE id=?", (iid,)).fetchone()
            if not row:
                return
            payload = json.loads(row["payload"])
            payload.update(payload_patch or {})
            self._conn.execute("UPDATE incidents SET status=?, payload=? WHERE id=?",
                               (status or row["status"], json.dumps(payload), iid))
            self._conn.commit()

    def get_incident(self, iid: str) -> dict | None:
        with self._lock:
            r = self._conn.execute("SELECT * FROM incidents WHERE id=?", (iid,)).fetchone()
        return self._inc(r) if r else None

    def list_incidents(self, n: int = 100) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM incidents ORDER BY ts DESC LIMIT ?", (n,)).fetchall()
        return [self._inc(r) for r in rows]

    @staticmethod
    def _inc(r: sqlite3.Row) -> dict:
        return {"id": r["id"], "ts": r["ts"], "kind": r["kind"], "severity": r["severity"],
                "status": r["status"], **json.loads(r["payload"])}

    def add_handoff(self, incident_id: str, from_agent: str, to_agent: str, payload: dict) -> str:
        hid = "HO-" + uuid.uuid4().hex[:8]
        with self._lock:
            self._conn.execute("INSERT INTO handoffs VALUES(?,?,?,?,?,?)",
                               (hid, time.time(), incident_id, from_agent, to_agent, json.dumps(payload)))
            self._conn.commit()
        return hid

    def list_handoffs(self, incident_id: str | None = None, n: int = 200) -> list[dict]:
        q, args = "SELECT * FROM handoffs", ()
        if incident_id:
            q, args = q + " WHERE incident_id=?", (incident_id,)
        with self._lock:
            rows = self._conn.execute(q + " ORDER BY ts DESC LIMIT ?", (*args, n)).fetchall()
        return [{"id": r["id"], "ts": r["ts"], "incident_id": r["incident_id"], "from": r["from_agent"],
                 "to": r["to_agent"], **json.loads(r["payload"])} for r in rows]

    def reset(self) -> None:
        self.flush()
        with self._lock:
            for t in ("traces", "incidents", "handoffs"):
                self._conn.execute(f"DELETE FROM {t}")
            self._conn.commit()
