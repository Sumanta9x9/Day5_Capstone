"""BlobStore: local filesystem stand-in for **Azure Blob Storage**.

Holds raw clinical documents and graph snapshots, namespaced by tenant.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol

from ..config import settings


class BlobStore(Protocol):
    def put(self, tenant_id: str, name: str, data: bytes) -> str: ...
    def get(self, tenant_id: str, name: str) -> bytes: ...
    def list(self, tenant_id: str) -> list[str]: ...


class LocalBlobStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root or settings.blob_dir)

    def _path(self, tenant_id: str, name: str) -> Path:
        safe = Path(name).name  # no path traversal out of the tenant folder
        return self.root / tenant_id / safe

    def put(self, tenant_id: str, name: str, data: bytes) -> str:
        p = self._path(tenant_id, name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return f"blob://{tenant_id}/{p.name}"

    def get(self, tenant_id: str, name: str) -> bytes:
        return self._path(tenant_id, name).read_bytes()

    def list(self, tenant_id: str) -> list[str]:
        d = self.root / tenant_id
        return sorted(p.name for p in d.iterdir()) if d.exists() else []

    def put_json(self, tenant_id: str, name: str, obj: object) -> str:
        return self.put(tenant_id, name, json.dumps(obj, indent=2).encode())
