"""Subgraph pruning & top-K edge filtering (token optimisation mechanism #1)."""
from __future__ import annotations

from ..adapters.graph_vector import Edge
from ..config import settings


def dedupe_edges(edges: list[Edge]) -> list[Edge]:
    """Drop duplicate (head, relation, tail) triples, keeping the highest-weight instance."""
    best: dict[tuple[str, str, str], Edge] = {}
    for e in edges:
        k = (e.head, e.relation, e.tail)
        if k not in best or e.weight > best[k].weight:
            best[k] = e
    return list(best.values())


HOP_DECAY = 0.8  # an edge d hops from its seed is scored weight * HOP_DECAY**d


def prune_edges(edges_by_seed: dict[str, list[Edge]], top_k: int | None = None,
                depth: dict[str, dict[str, int]] | None = None) -> list[Edge]:
    """Keep the top-K triples per seed entity, then globally dedupe.

    Ranking is edge weight, decayed by hop distance from the seed when ``depth`` (seed -> edge id -> hops)
    is given, so nearby evidence is not crowded out by heavy edges 3 hops away."""
    k = top_k or settings.top_k_edges
    kept: list[Edge] = []
    for seed, edges in edges_by_seed.items():
        d = (depth or {}).get(seed, {})
        score = lambda e: e.weight * HOP_DECAY ** d.get(e.id, 0)
        kept.extend(sorted(dedupe_edges(edges), key=score, reverse=True)[:k])
    return dedupe_edges(kept)
