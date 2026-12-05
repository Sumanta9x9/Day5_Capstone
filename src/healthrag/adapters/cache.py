"""SemanticCache: in-process stand-in for **Azure Cache for Redis**.

Serves cached answers/subgraphs when the query embedding's cosine similarity to a
cached query is >= ``cache_cosine_threshold`` (0.94). Keys are tenant-scoped so one
tenant can never be served another tenant's cached subgraph.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

import numpy as np

from ..config import settings


@dataclass
class CacheEntry:
    embedding: np.ndarray
    value: dict
    created: float = field(default_factory=time.time)


class SemanticCache:
    def __init__(self, threshold: float | None = None, ttl_s: float = 3600.0, max_items: int = 2000) -> None:
        self.threshold = threshold if threshold is not None else settings.cache_cosine_threshold
        self.ttl_s = ttl_s
        self.max_items = max_items
        self._items: dict[str, list[CacheEntry]] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, tenant_id: str, embedding: np.ndarray) -> tuple[dict | None, float]:
        """Return (value, similarity). Embeddings must be L2-normalised."""
        now = time.time()
        best, best_sim = None, -1.0
        with self._lock:
            live = [e for e in self._items.get(tenant_id, []) if now - e.created < self.ttl_s]
            self._items[tenant_id] = live
            for e in live:
                sim = float(np.dot(e.embedding, embedding))
                if sim > best_sim:
                    best, best_sim = e, sim
            if best is not None and best_sim >= self.threshold:
                self.hits += 1
                return best.value, best_sim
            self.misses += 1
        return None, max(best_sim, 0.0)

    def put(self, tenant_id: str, embedding: np.ndarray, value: dict) -> None:
        with self._lock:
            items = self._items.setdefault(tenant_id, [])
            items.append(CacheEntry(embedding=embedding, value=value))
            if len(items) > self.max_items:
                del items[0 : len(items) - self.max_items]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self.hits = self.misses = 0

    @property
    def hit_ratio(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total else 0.0
