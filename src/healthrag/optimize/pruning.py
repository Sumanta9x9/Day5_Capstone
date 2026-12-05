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


# Question wording -> relation types it asks about. A matching edge is ranked higher so that, for a multi-hop chain such as
# "... which procedure for that condition needs prior authorization?", the far-hop requires_prior_auth edge is not crowded out
# of the top-K by heavier, nearer, irrelevant edges.
INTENT_RELATIONS = (
    (("prior auth", "prior-auth", "authorization", "authorisation"), "requires_prior_auth"),
    (("treat", "indicated for", "condition is", "condition does", "what condition", "which condition", " for?"), "treats"),
    (("interact",), "interacts_with"), (("inhibit",), "inhibits"), (("metabolis", "metaboliz", "substrate"), "metabolised_by"),
    (("renal", "dose adjust", "dosing"), "requires_dose_adjustment"), (("contraindicat",), "contraindicated_with"),
    (("governed", "policy", "sop", "regulation"), "governed_by"),
)
INTENT_BOOST = 1.6


def intent_boost(query: str) -> dict[str, float]:
    import os
    if os.environ.get("HRAG_INTENT_BOOST", "on") == "off":
        return {}
    q = query.lower()
    return {rel: INTENT_BOOST for cues, rel in INTENT_RELATIONS if any(c in q for c in cues)}


def prune_edges(edges_by_seed: dict[str, list[Edge]], top_k: int | None = None,
                depth: dict[str, dict[str, int]] | None = None, boost: dict[str, float] | None = None) -> list[Edge]:
    """Keep the top-K triples per seed entity, then globally dedupe.

    Ranking is edge weight, decayed by hop distance from the seed when ``depth`` (seed -> edge id -> hops)
    is given, so nearby evidence is not crowded out by heavy edges 3 hops away."""
    k = top_k or settings.top_k_edges
    kept: list[Edge] = []
    for seed, edges in edges_by_seed.items():
        d = (depth or {}).get(seed, {})
        score = lambda e: e.weight * HOP_DECAY ** d.get(e.id, 0) * (boost or {}).get(e.relation, 1.0)
        kept.extend(sorted(dedupe_edges(edges), key=score, reverse=True)[:k])
    return dedupe_edges(kept)
