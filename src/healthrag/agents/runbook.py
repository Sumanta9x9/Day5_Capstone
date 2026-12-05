"""JSON-backed SRE runbook. Seed entries ship with the system; RCA-proposed entries are
appended only after human approval (``append_approved``)."""
from __future__ import annotations

import copy
import json
import threading
import time
import uuid
from pathlib import Path

from ..config import settings

SEED: list[dict] = [
    {"id": "RB-001", "symptom": "latency_spike", "action": "reduce_max_hops",
     "params": {"to": 1}, "source": "seed"},
    {"id": "RB-002", "symptom": "rate_limit_429", "action": "switch_fallback_model",
     "params": {}, "source": "seed"},
    {"id": "RB-003", "symptom": "cosmos_throttle", "action": "open_circuit_breaker+serve_cache",
     "params": {}, "source": "seed"},
]


class Runbook:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else Path(settings.runbook_path)
        self._lock = threading.RLock()

    def _load(self) -> list[dict]:
        with self._lock:
            if not self.path.exists():
                self._save(copy.deepcopy(SEED))
            try:
                return json.loads(self.path.read_text())
            except (json.JSONDecodeError, OSError):
                self._save(copy.deepcopy(SEED))
                return copy.deepcopy(SEED)

    def _save(self, entries: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(entries, indent=2))
        tmp.replace(self.path)

    def list(self) -> list[dict]:
        return self._load()

    def lookup(self, symptom: str) -> dict | None:
        """Latest matching entry (an approved entry overrides an older one)."""
        hits = [e for e in self._load() if e.get("symptom") == symptom]
        return hits[-1] if hits else None

    def append_approved(self, entry: dict, approved_by: str) -> dict:
        with self._lock:
            entries = self._load()
            new = {"id": entry.get("id") or "RB-" + uuid.uuid4().hex[:6],
                   "symptom": entry["symptom"], "action": entry["action"],
                   "params": entry.get("params", {}), "source": "approved_rca",
                   "approved_by": approved_by, "approved_at": time.time()}
            if entry.get("proposal_id"):
                new["proposal_id"] = entry["proposal_id"]
            entries.append(new)
            self._save(entries)
            return new

    def reset_to_seed(self) -> None:
        with self._lock:
            self._save(copy.deepcopy(SEED))


runbook = Runbook()
