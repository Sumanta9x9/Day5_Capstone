from healthrag.adapters.graph_vector import Edge
from healthrag.optimize.pruning import intent_boost, prune_edges


def test_intent_boost_maps_question_wording_to_relations(monkeypatch):
    monkeypatch.delenv("HRAG_INTENT_BOOST", raising=False)
    b = intent_boost("Which procedure for that condition needs prior authorization?")
    assert b["requires_prior_auth"] > 1 and "inhibits" not in b
    assert intent_boost("What is the weather") == {}
    monkeypatch.setenv("HRAG_INTENT_BOOST", "off")
    assert intent_boost("prior authorization") == {}


def test_boost_lifts_a_lighter_matching_edge_into_top_k():
    heavy = [Edge(f"h{i}", "a", "governed_by", f"p{i}", 1.0, "d", "c") for i in range(3)]
    light = Edge("pa", "a", "requires_prior_auth", "proc", 0.8, "d", "c")
    plain = prune_edges({"a": heavy + [light]}, top_k=3)
    boosted = prune_edges({"a": heavy + [light]}, top_k=3, boost={"requires_prior_auth": 1.6})
    assert "pa" not in {e.id for e in plain} and "pa" in {e.id for e in boosted}
