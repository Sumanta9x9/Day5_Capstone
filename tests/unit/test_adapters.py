import numpy as np

from healthrag.adapters.cache import SemanticCache
from healthrag.adapters.graph_vector import Edge, GraphVectorStore


def _unit(v):
    v = np.asarray(v, dtype="float32")
    return v / np.linalg.norm(v)


def test_tenant_isolation_edges_and_vectors(tmp_path):
    s = GraphVectorStore(tmp_path / "g.db", tmp_path / "idx", dim=4)
    s.upsert_edge("A", Edge("e1", "drugX", "inhibits", "cyp3a4", 1.0, "d1", "c1"))
    s.upsert_edge("B", Edge("e2", "drugY", "inhibits", "cyp3a4", 1.0, "d2", "c2"))
    assert [e.id for e in s.edges_of("A", "cyp3a4")] == ["e1"]
    assert [e.id for e in s.edges_of("B", "cyp3a4")] == ["e2"]
    s.build_vector_index("A", "entity", ["drugX"], np.array([_unit([1, 0, 0, 0])]))
    assert s.vector_search("B", "entity", _unit([1, 0, 0, 0])) == []
    assert s.vector_search("A", "entity", _unit([1, 0, 0, 0]))[0][0] == "drugX"


def test_cache_threshold_and_tenant_scope():
    c = SemanticCache(threshold=0.94)
    c.put("A", _unit([1, 0, 0]), {"answer": "x"})
    assert c.get("A", _unit([1, 0.1, 0]))[0] == {"answer": "x"}   # cos ~0.995
    assert c.get("A", _unit([1, 1, 0]))[0] is None                 # cos ~0.707
    assert c.get("B", _unit([1, 0, 0]))[0] is None                 # other tenant
