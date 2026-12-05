"""GraphVectorStore: SQLite + hnswlib stand-in for **Azure Cosmos DB**
(entity-relation adjacency lists + DiskANN/HNSW vectors, partitioned by ``hospital_tenant_id``).

Tenant isolation: every public method requires ``tenant_id`` and every SQL statement and
vector lookup filters on it. There is deliberately no method that reads across tenants.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import hnswlib
import numpy as np

from ..config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities(
  tenant_id TEXT NOT NULL, id TEXT NOT NULL, type TEXT, name TEXT, description TEXT,
  aliases TEXT, codes TEXT, PRIMARY KEY(tenant_id, id));
CREATE TABLE IF NOT EXISTS edges(
  tenant_id TEXT NOT NULL, id TEXT NOT NULL, head TEXT, relation TEXT, tail TEXT,
  weight REAL DEFAULT 1.0, doc_id TEXT, chunk_id TEXT, PRIMARY KEY(tenant_id, id));
CREATE INDEX IF NOT EXISTS ix_edges_head ON edges(tenant_id, head);
CREATE INDEX IF NOT EXISTS ix_edges_tail ON edges(tenant_id, tail);
CREATE TABLE IF NOT EXISTS chunks(
  tenant_id TEXT NOT NULL, id TEXT NOT NULL, doc_id TEXT, section TEXT, text TEXT,
  tokens INTEGER, entity_ids TEXT, PRIMARY KEY(tenant_id, id));
CREATE TABLE IF NOT EXISTS communities(
  tenant_id TEXT NOT NULL, id TEXT NOT NULL, summary TEXT, entity_ids TEXT,
  level INTEGER DEFAULT 1, parent_id TEXT,
  PRIMARY KEY(tenant_id, id));
CREATE TABLE IF NOT EXISTS vec_meta(
  tenant_id TEXT NOT NULL, level TEXT NOT NULL, label INTEGER NOT NULL, ref_id TEXT NOT NULL,
  PRIMARY KEY(tenant_id, level, label));
"""

# Embedding granularities. "community" = hierarchy level 1 (fine communities), "community2" = level 2 (parent communities
# over the contracted community graph). Every vec_meta row and index file is keyed by tenant, so scoping is unchanged.
LEVELS = ("entity", "community", "community2", "chunk")
COMMUNITY_LEVEL_NAME = {1: "community", 2: "community2"}

# Request-unit costs, loosely modelled on Cosmos DB: a point read is ~1 RU, a query costs more and grows with results.
RU_POINT_READ, RU_VECTOR_SEARCH, RU_EDGE_QUERY, RU_PER_EDGE = 1.0, 5.0, 2.0, 0.1


class DatastoreThrottled(Exception):
    """Local equivalent of Cosmos DB HTTP 429 / RequestRateTooLarge. The message keeps the 'cosmos ... 429' wording so the
    Observability agent classifies it as a datastore throttle (not an LLM rate limit)."""

    def __init__(self, retry_after_ms: float) -> None:
        self.retry_after_ms = retry_after_ms
        super().__init__(f"CosmosDB 429 RequestRateTooLarge (throttled); retry after {retry_after_ms:.0f} ms")


class RUBucket:
    """Token bucket of request units per second. ``rate <= 0`` disables throttling (the default)."""

    def __init__(self, rate: float) -> None:
        self.rate, self.tokens, self.t = float(rate), float(rate), time.monotonic()
        self._lock = threading.Lock()
        self.consumed = 0.0
        self.throttled = 0

    def charge(self, ru: float) -> None:
        if self.rate <= 0:
            self.consumed += ru
            return
        with self._lock:
            now = time.monotonic()
            self.tokens = min(self.rate, self.tokens + (now - self.t) * self.rate)
            self.t = now
            if self.tokens < ru:
                self.throttled += 1
                raise DatastoreThrottled(1000.0 * (ru - self.tokens) / self.rate)
            self.tokens -= ru
            self.consumed += ru


@dataclass
class Edge:
    id: str
    head: str
    relation: str
    tail: str
    weight: float
    doc_id: str
    chunk_id: str


class GraphVectorStore:
    def __init__(self, db_path: Path | None = None, hnsw_dir: Path | None = None, dim: int = 768) -> None:
        self.db_path = Path(db_path or settings.graph_db_path)
        self.hnsw_dir = Path(hnsw_dir or settings.hnsw_dir)
        self.dim = dim
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.hnsw_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._migrate()
        self._indexes: dict[tuple[str, str], hnswlib.Index] = {}
        self.ru = RUBucket(settings.ru_per_second)

    def _migrate(self) -> None:
        """Old DBs (pre-hierarchy) lack communities.level/parent_id: add them in place so opening never crashes.
        Their rows read as level 1 with no parent; a --rebuild is needed to get the level-2 hierarchy."""
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(communities)")}
        for col, ddl in (("level", "INTEGER DEFAULT 1"), ("parent_id", "TEXT")):
            if col not in cols:
                self._conn.execute(f"ALTER TABLE communities ADD COLUMN {col} {ddl}")
        self._conn.commit()

    # ---------- writes (used by the ingestion pipeline) ----------
    def upsert_entity(self, tenant_id: str, e: dict) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO entities VALUES(?,?,?,?,?,?,?)",
                (tenant_id, e["id"], e.get("type"), e.get("name"), e.get("description", ""),
                 json.dumps(e.get("aliases", [])), json.dumps(e.get("codes", {}))))
            self._conn.commit()

    def upsert_edge(self, tenant_id: str, e: Edge) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO edges VALUES(?,?,?,?,?,?,?,?)",
                (tenant_id, e.id, e.head, e.relation, e.tail, e.weight, e.doc_id, e.chunk_id))
            self._conn.commit()

    def upsert_chunk(self, tenant_id: str, c: dict) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO chunks VALUES(?,?,?,?,?,?,?)",
                (tenant_id, c["id"], c["doc_id"], c.get("section", ""), c["text"],
                 c.get("tokens", 0), json.dumps(c.get("entity_ids", []))))
            self._conn.commit()

    def upsert_community(self, tenant_id: str, c: dict) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO communities(tenant_id, id, summary, entity_ids, level, parent_id) VALUES(?,?,?,?,?,?)",
                (tenant_id, c["id"], c["summary"], json.dumps(c["entity_ids"]), int(c.get("level", 1)), c.get("parent_id")))
            self._conn.commit()

    def build_vector_index(self, tenant_id: str, level: str, ref_ids: list[str], vectors: np.ndarray) -> None:
        assert level in LEVELS and len(ref_ids) == len(vectors)
        idx = hnswlib.Index(space="cosine", dim=self.dim)
        idx.init_index(max_elements=max(len(ref_ids), 1) + 64, ef_construction=200, M=16)
        idx.add_items(vectors, np.arange(len(ref_ids)))
        idx.set_ef(64)
        with self._lock:
            idx.save_index(str(self.hnsw_dir / f"{tenant_id}__{level}.bin"))
            self._conn.execute("DELETE FROM vec_meta WHERE tenant_id=? AND level=?", (tenant_id, level))
            self._conn.executemany("INSERT INTO vec_meta VALUES(?,?,?,?)",
                                   [(tenant_id, level, i, r) for i, r in enumerate(ref_ids)])
            self._conn.commit()
            self._indexes[(tenant_id, level)] = idx

    def clear_tenant(self, tenant_id: str) -> None:
        with self._lock:
            for t in ("entities", "edges", "chunks", "communities", "vec_meta"):
                self._conn.execute(f"DELETE FROM {t} WHERE tenant_id=?", (tenant_id,))
            self._conn.commit()
            for lv in LEVELS:
                self._indexes.pop((tenant_id, lv), None)

    # ---------- reads (every one is tenant-scoped) ----------
    def _index(self, tenant_id: str, level: str) -> hnswlib.Index | None:
        key = (tenant_id, level)
        if key not in self._indexes:
            p = self.hnsw_dir / f"{tenant_id}__{level}.bin"
            if not p.exists():
                return None
            idx = hnswlib.Index(space="cosine", dim=self.dim)
            idx.load_index(str(p))
            idx.set_ef(64)
            self._indexes[key] = idx
        return self._indexes[key]

    def vector_search(self, tenant_id: str, level: str, query: np.ndarray, k: int = 10) -> list[tuple[str, float]]:
        """Return [(ref_id, cosine_similarity)] best first."""
        self.ru.charge(RU_VECTOR_SEARCH)
        idx = self._index(tenant_id, level)
        if idx is None or idx.get_current_count() == 0:
            return []
        labels, dists = idx.knn_query(query.reshape(1, -1), k=min(k, idx.get_current_count()))
        with self._lock:
            rows = self._conn.execute(
                f"SELECT label, ref_id FROM vec_meta WHERE tenant_id=? AND level=? AND label IN ({','.join('?'*len(labels[0]))})",
                (tenant_id, level, *[int(x) for x in labels[0]])).fetchall()
        ref = {r["label"]: r["ref_id"] for r in rows}
        return [(ref[int(l)], 1.0 - float(d)) for l, d in zip(labels[0], dists[0]) if int(l) in ref]

    def edges_of(self, tenant_id: str, entity_id: str) -> list[Edge]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM edges WHERE tenant_id=? AND (head=? OR tail=?)",
                (tenant_id, entity_id, entity_id)).fetchall()
        self.ru.charge(RU_EDGE_QUERY + RU_PER_EDGE * len(rows))
        return [Edge(r["id"], r["head"], r["relation"], r["tail"], r["weight"], r["doc_id"], r["chunk_id"]) for r in rows]

    def get_entity(self, tenant_id: str, entity_id: str) -> dict | None:
        self.ru.charge(RU_POINT_READ)
        with self._lock:
            r = self._conn.execute("SELECT * FROM entities WHERE tenant_id=? AND id=?", (tenant_id, entity_id)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["aliases"], d["codes"] = json.loads(d["aliases"] or "[]"), json.loads(d["codes"] or "{}")
        return d

    def all_entities(self, tenant_id: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM entities WHERE tenant_id=?", (tenant_id,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["aliases"], d["codes"] = json.loads(d["aliases"] or "[]"), json.loads(d["codes"] or "{}")
            out.append(d)
        return out

    def all_edges(self, tenant_id: str) -> list[Edge]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM edges WHERE tenant_id=?", (tenant_id,)).fetchall()
        return [Edge(r["id"], r["head"], r["relation"], r["tail"], r["weight"], r["doc_id"], r["chunk_id"]) for r in rows]

    def get_chunk(self, tenant_id: str, chunk_id: str) -> dict | None:
        self.ru.charge(RU_POINT_READ)
        with self._lock:
            r = self._conn.execute("SELECT * FROM chunks WHERE tenant_id=? AND id=?", (tenant_id, chunk_id)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["entity_ids"] = json.loads(d["entity_ids"] or "[]")
        return d

    def all_chunks(self, tenant_id: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM chunks WHERE tenant_id=?", (tenant_id,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["entity_ids"] = json.loads(d["entity_ids"] or "[]")
            out.append(d)
        return out

    def get_community(self, tenant_id: str, community_id: str) -> dict | None:
        with self._lock:
            r = self._conn.execute("SELECT * FROM communities WHERE tenant_id=? AND id=?", (tenant_id, community_id)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["entity_ids"] = json.loads(d["entity_ids"])
        d["level"] = d.get("level") or 1
        return d

    def list_communities(self, tenant_id: str, level: int | None = None) -> list[dict]:
        q, a = "SELECT * FROM communities WHERE tenant_id=?", [tenant_id]
        if level is not None:
            q, a = q + " AND level=?", a + [level]
        with self._lock:
            rows = self._conn.execute(q + " ORDER BY id", a).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["entity_ids"] = json.loads(d["entity_ids"])
            d["level"] = d.get("level") or 1
            out.append(d)
        return out

    def stats(self, tenant_id: str) -> dict:
        with self._lock:
            q = lambda t: self._conn.execute(f"SELECT COUNT(*) c FROM {t} WHERE tenant_id=?", (tenant_id,)).fetchone()["c"]
            return {"entities": q("entities"), "edges": q("edges"), "chunks": q("chunks"), "communities": q("communities")}
