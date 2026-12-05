import hashlib
import sqlite3

import numpy as np
import pytest

from healthrag.adapters.blob import LocalBlobStore
from healthrag.adapters.graph_vector import GraphVectorStore
from healthrag.graph.retrieval import find_seeds, global_seeds
from healthrag.pipeline.index import detect_hierarchy, summarize_parent
from healthrag.pipeline.ingest import ingest_tenant
from healthrag.pipeline.normalize import default_resolver


class FakeEmbedder:
    dim = 768

    def encode(self, texts):
        out = []
        for t in texts:
            v = np.random.default_rng(int(hashlib.md5(t.encode()).hexdigest()[:8], 16)).normal(size=768).astype("float32")
            out.append(v / np.linalg.norm(v))
        return np.array(out, dtype="float32").reshape(-1, 768)


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    d = tmp_path_factory.mktemp("hier")
    s = GraphVectorStore(d / "g.db", d / "idx")
    b = LocalBlobStore(d / "blob")
    for t in ("hospital_alpha", "hospital_beta"):
        ingest_tenant(t, s, b, rebuild=True, mode="offline", embedder=FakeEmbedder())
    return s


def test_hierarchy_has_two_levels_and_every_l1_has_parent(store):
    for t in ("hospital_alpha", "hospital_beta"):
        l1, l2 = store.list_communities(t, 1), store.list_communities(t, 2)
        assert len(l1) >= 2 and len(l2) >= 1 and len(l2) < len(l1)
        l2_ids = {c["id"] for c in l2}
        assert all(c["parent_id"] in l2_ids for c in l1)
        assert all(c["parent_id"] is None for c in l2)
        # parent members are exactly the union of their children
        for p in l2:
            kids = [c for c in l1 if c["parent_id"] == p["id"]]
            assert kids and set(p["entity_ids"]) == {e for k in kids for e in k["entity_ids"]}
            assert p["summary"].startswith("Parent community of")
        assert store.get_community(t, l1[0]["id"])["level"] == 1


def test_both_levels_indexed(store):
    q = FakeEmbedder().encode(["x"])[0]
    for lv, n in (("community", "community:"), ("community2", "community2:")):
        hits = store.vector_search("hospital_alpha", lv, q, k=50)
        assert hits and all(r.startswith(n) for r, _ in hits)


def test_tenant_scoping_of_communities_and_global_seeds(store):
    q = FakeEmbedder().encode(["anything broad"])[0]
    beta_ents = {e["id"] for e in store.all_entities("hospital_beta")}
    beta_com = {c["id"] for c in store.list_communities("hospital_beta")}
    for lv in ("community", "community2"):
        assert {r for r, _ in store.vector_search("hospital_beta", lv, q, k=50)} <= beta_com
    seeds = global_seeds(store, "hospital_beta", q)
    assert seeds and set(seeds) <= beta_ents
    assert "policy:rdp_01" not in beta_ents  # alpha-only content never leaks
    assert global_seeds(store, "hospital_unknown", q) == []
    assert store.list_communities("hospital_unknown") == []


def test_find_seeds_unchanged_for_named_entities_and_switchable(store, monkeypatch):
    q = FakeEmbedder().encode(["x"])[0]
    monkeypatch.setenv("HRAG_COMMUNITY_SEEDS", "on")
    named_on = find_seeds(store, "hospital_alpha", "What does Eliquis interact with?", q)
    broad_on = find_seeds(store, "hospital_alpha", "Which rules are broadly important?", q)
    monkeypatch.setenv("HRAG_COMMUNITY_SEEDS", "off")
    named_off = find_seeds(store, "hospital_alpha", "What does Eliquis interact with?", q)
    broad_off = find_seeds(store, "hospital_alpha", "Which rules are broadly important?", q)
    assert named_on == named_off and named_on[0] == "drug:apixaban"
    assert broad_on[:len(broad_off)] == broad_off and len(broad_on) > len(broad_off)


def test_detect_hierarchy_covers_isolated_communities():
    from healthrag.adapters.graph_vector import Edge
    ents = ["a", "b", "c", "d", "x", "y"]
    edges = [Edge("1", "a", "treats", "b", 1, "d", "c"), Edge("2", "c", "treats", "d", 1, "d", "c"),
             Edge("3", "b", "treats", "c", 0.1, "d", "c"), Edge("4", "x", "treats", "y", 1, "d", "c")]
    l1, groups = detect_hierarchy(ents, edges)
    assert sorted(i for g in groups for i in g) == list(range(len(l1)))  # partition of level-1 communities
    assert len(groups) < len(l1) or len(l1) == 1


def test_summarize_parent_is_capped():
    from healthrag.adapters.graph_vector import Edge
    r = default_resolver()
    ents = list(r.entities)[:14]
    edges = [Edge(f"e{i}", ents[i], "treats", ents[i + 1], 1.0 - i / 100, "d", "c") for i in range(13)]
    s = summarize_parent(r, [ents[:7], ents[7:]], edges, per_child=3, cap=4)
    assert s.count(" treats ") <= 4


def test_old_db_without_level_columns_opens_and_migrates(tmp_path):
    db = tmp_path / "old.db"
    c = sqlite3.connect(db)
    c.executescript("CREATE TABLE communities(tenant_id TEXT NOT NULL, id TEXT NOT NULL, summary TEXT, entity_ids TEXT, "
                    "PRIMARY KEY(tenant_id, id)); INSERT INTO communities VALUES('t','community:00','s','[\"a\"]');")
    c.commit(); c.close()
    s = GraphVectorStore(db, tmp_path / "idx")
    got = s.get_community("t", "community:00")
    assert got["level"] == 1 and got["parent_id"] is None
    s.upsert_community("t", {"id": "community2:00", "summary": "p", "entity_ids": ["a"], "level": 2})
    assert [x["id"] for x in s.list_communities("t", 2)] == ["community2:00"]
    GraphVectorStore(db, tmp_path / "idx")  # reopening an already-migrated DB is a no-op
