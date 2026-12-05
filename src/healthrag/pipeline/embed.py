"""Embedder: singleton wrapper over sentence-transformers BAAI/bge-base-en-v1.5 (CPU, local files)."""
from __future__ import annotations

import os
import threading

import numpy as np

from ..config import settings

QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "


class Embedder:
    _inst: "Embedder | None" = None
    _lock = threading.Lock()

    def __new__(cls):
        with cls._lock:
            if cls._inst is None:
                inst = super().__new__(cls)
                inst._model = None
                cls._inst = inst
        return cls._inst

    @property
    def dim(self) -> int:
        return 768

    def _load(self):
        if self._model is None:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(settings.embedding_model, device="cpu", local_files_only=True)
        return self._model

    def encode(self, texts: list[str], batch_size: int = 32) -> np.ndarray:
        """-> float32 (n, 768), L2-normalised. Documents/passages: no instruction prefix."""
        if not texts:
            return np.zeros((0, self.dim), dtype="float32")
        v = self._load().encode(list(texts), batch_size=batch_size, normalize_embeddings=True,
                                convert_to_numpy=True, show_progress_bar=False)
        return np.ascontiguousarray(v, dtype="float32")

    _qmemo: dict = {}

    def encode_query(self, query: str) -> np.ndarray:
        """-> float32 (768,) L2-normalised, with the bge query instruction prefix."""
        key = " ".join(query.split()).lower()
        hit = self._qmemo.get(key)
        if hit is not None:
            return hit
        v = self.encode([QUERY_INSTRUCTION + query])[0]
        if len(self._qmemo) >= 4096:  # bounded; repeated clinical queries skip the model entirely
            self._qmemo.pop(next(iter(self._qmemo)))
        self._qmemo[key] = v
        return v
