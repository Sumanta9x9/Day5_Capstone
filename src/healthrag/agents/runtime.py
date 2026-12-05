"""Live runtime knobs. ONLY the SRE agent may call the mutators (see agents/sre.py).

The API reads ``runtime.snapshot()`` per request. Nothing else (Observability, RCA,
red-team) imports or calls the mutators; tests assert this for RCA.
"""
from __future__ import annotations

import threading
import time

from ..config import settings


class RuntimeState:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._max_hops = settings.max_hops
        self._circuit_open = False
        self._circuit_opened_at: float | None = None
        self._model = settings.llm_model
        self._load_shed = False

    # ---- read side (safe for anyone) ----
    @property
    def max_hops(self) -> int:
        return self._max_hops

    @property
    def circuit_open(self) -> bool:
        return self._circuit_open

    @property
    def circuit_opened_at(self) -> float | None:
        return self._circuit_opened_at

    @property
    def model(self) -> str:
        return self._model

    @property
    def load_shed(self) -> bool:
        return self._load_shed

    def snapshot(self) -> dict:
        with self._lock:
            return {"max_hops": self._max_hops, "circuit_open": self._circuit_open,
                    "model": self._model, "load_shed": self._load_shed}

    # ---- mutators: SRE ONLY ----
    def set_max_hops(self, n: int) -> int:
        with self._lock:
            self._max_hops = max(1, min(3, int(n)))
            return self._max_hops

    def open_circuit(self, now: float | None = None) -> None:
        with self._lock:
            self._circuit_open = True
            self._circuit_opened_at = time.time() if now is None else now

    def close_circuit(self) -> None:
        with self._lock:
            self._circuit_open = False
            self._circuit_opened_at = None

    def set_model(self, model: str) -> None:
        with self._lock:
            self._model = model

    def set_load_shed(self, on: bool) -> None:
        with self._lock:
            self._load_shed = bool(on)

    def reset(self) -> None:
        with self._lock:
            self._max_hops = settings.max_hops
            self._circuit_open = False
            self._circuit_opened_at = None
            self._model = settings.llm_model
            self._load_shed = False


runtime = RuntimeState()
