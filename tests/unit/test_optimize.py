from healthrag.adapters.graph_vector import Edge
from healthrag.optimize.pruning import dedupe_edges, prune_edges
from healthrag.optimize.token_metrics import report


def _e(i, w, h="a", r="r", t=None):
    return Edge(f"e{i}", h, r, t or f"t{i}", w, "d", "c")


def test_prune_keeps_top_k_by_weight_per_seed():
    edges = [_e(i, i / 100) for i in range(40)]
    kept = prune_edges({"a": edges}, top_k=15)
    assert len(kept) == 15 and min(e.weight for e in kept) >= 0.25


def test_dedupe_keeps_highest_weight():
    out = dedupe_edges([_e(1, 0.2, t="x"), _e(2, 0.9, t="x")])
    assert len(out) == 1 and out[0].weight == 0.9


def test_cache_hit_reports_zero_optimized_tokens():
    r = report("word " * 100, "word " * 10, cache_hit=True)
    assert r["optimized"] == 0 and r["reduction_pct"] == 100.0
