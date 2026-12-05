"""Hyperparameter API: all six are visible, edits are operator-gated, validated and audited."""
import pytest
from fastapi.testclient import TestClient

from healthrag.api import main
from healthrag.config import settings


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_CONFIG_AUDIT", tmp_path / "audit.jsonl")
    monkeypatch.setattr(main, "get_service", lambda: type("S", (), {"engine": type("E", (), {"cache": type("C", (), {"threshold": 0.94})()})()})())
    monkeypatch.delenv("HRAG_ADMIN_TOKEN", raising=False)
    for k in ("top_k_edges", "rrf_k", "cache_cosine_threshold"):
        monkeypatch.setattr(settings, k, getattr(settings, k))  # restore after the test
    return TestClient(main.app, client=("127.0.0.1", 5000))


def test_get_lists_all_six_hyperparameters(client):
    keys = {f["key"] for f in client.get("/api/config").json()["fields"]}
    assert {"chunk_size_tokens", "chunk_overlap_tokens", "max_hops", "top_k_edges", "rrf_k", "synthesis_temperature",
            "extraction_temperature", "cache_cosine_threshold"} <= keys


def test_put_applies_and_audits(client):
    r = client.put("/api/config", json={"changes": {"top_k_edges": 10}, "reviewer": "dr.reviewer"})
    assert r.status_code == 200 and settings.top_k_edges == 10
    assert client.get("/api/config").json()["audit"][0]["changes"]["top_k_edges"]["to"] == 10


def test_read_only_and_bounds_and_unknown(client):
    assert client.put("/api/config", json={"changes": {"max_hops": 1}, "reviewer": "dr.reviewer"}).status_code == 409
    assert client.put("/api/config", json={"changes": {"chunk_size_tokens": 300}, "reviewer": "dr.reviewer"}).status_code == 409
    assert client.put("/api/config", json={"changes": {"rrf_k": 0}, "reviewer": "dr.reviewer"}).status_code == 422
    assert client.put("/api/config", json={"changes": {"nope": 1}, "reviewer": "dr.reviewer"}).status_code == 400


def test_non_loopback_caller_is_refused(client, monkeypatch):
    monkeypatch.delenv("HRAG_ADMIN_TOKEN", raising=False)
    remote = TestClient(main.app, client=("10.1.2.3", 5000))
    assert remote.put("/api/config", json={"changes": {"rrf_k": 50}, "reviewer": "dr.reviewer"}).status_code == 403
