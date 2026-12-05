"""Hybrid retrieval: dense entry points + graph centrality fused by RRF, then 1-3 hop traversal,
then top-K edge pruning. This is the core of the Graph RAG query path."""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field

import numpy as np

from ..adapters.graph_vector import Edge, GraphVectorStore
from ..config import settings
from ..optimize.pruning import dedupe_edges, prune_edges
from ..pipeline.normalize import default_resolver


@dataclass
class Subgraph:
    seeds: list[str]
    edges: list[Edge]                      # pruned
    chunks: list[dict]                     # ranked supporting chunks
    entities: dict[str, dict] = field(default_factory=dict)
    raw_edges: list[Edge] = field(default_factory=list)   # unpruned (baseline accounting)
    raw_chunks: list[dict] = field(default_factory=list)
    max_hops: int = 2
    hop_of: dict[str, int] = field(default_factory=dict)  # entity -> min hop distance from any seed


def rrf(rank_lists: list[list[str]], k: int | None = None) -> dict[str, float]:
    """Reciprocal Rank Fusion: score(d) = sum 1/(k + rank)."""
    k = k or settings.rrf_k
    scores: dict[str, float] = defaultdict(float)
    for ranks in rank_lists:
        for r, item in enumerate(ranks, start=1):
            scores[item] += 1.0 / (k + r)
    return dict(scores)


def find_seeds(store: GraphVectorStore, tenant: str, query: str, qvec: np.ndarray, n: int = 4) -> list[str]:
    """Seeds = exact canonical mentions (always kept) + RRF(dense entity rank, graph centrality rank)."""
    exact = default_resolver().resolve_all(query)
    dense = [r for r, _ in store.vector_search(tenant, "entity", qvec, k=12)]
    # chunks also point at entities: use them as a third dense signal
    via_chunks: list[str] = []
    for cid, _ in store.vector_search(tenant, "chunk", qvec, k=4):
        ch = store.get_chunk(tenant, cid)
        via_chunks += [e for e in (ch["entity_ids"] if ch else []) if e not in via_chunks]
    pool = list(dict.fromkeys(dense + via_chunks))
    degree = {e: len(store.edges_of(tenant, e)) for e in pool}
    centrality = sorted(pool, key=lambda e: degree[e], reverse=True)
    fused = rrf([dense, centrality, via_chunks])
    ranked = sorted(fused, key=fused.get, reverse=True)
    seeds = list(exact)
    for e in ranked:
        if len(seeds) >= max(n, len(exact)):
            break
        if e not in seeds:
            seeds.append(e)
    return seeds


def traverse(store: GraphVectorStore, tenant: str, seeds: list[str], max_hops: int):
    """BFS from each seed up to max_hops. Returns (edges by seed, min hop per entity, edge depth per seed)."""
    by_seed: dict[str, list[Edge]] = {}
    hop_of: dict[str, int] = {}
    depth: dict[str, dict[str, int]] = {}
    for seed in seeds:
        seen, edges, q = {seed}, [], deque([(seed, 0)])
        depth[seed] = {}
        hop_of[seed] = 0
        while q:
            node, d = q.popleft()
            if d >= max_hops:
                continue
            for e in store.edges_of(tenant, node):
                edges.append(e)
                depth[seed].setdefault(e.id, d)
                nxt = e.tail if e.head == node else e.head
                if nxt not in seen:
                    seen.add(nxt)
                    hop_of[nxt] = min(hop_of.get(nxt, 99), d + 1)
                    q.append((nxt, d + 1))
        by_seed[seed] = edges
    return by_seed, hop_of, depth


def retrieve(store: GraphVectorStore, tenant: str, query: str, qvec: np.ndarray,
             max_hops: int | None = None, top_k: int | None = None, n_chunks: int = 5) -> Subgraph:
    max_hops = max_hops or settings.max_hops
    seeds = find_seeds(store, tenant, query, qvec)
    by_seed, hop_of, depth = traverse(store, tenant, seeds, max_hops)
    raw = dedupe_edges([e for es in by_seed.values() for e in es])
    pruned = prune_edges(by_seed, top_k, depth)

    # supporting chunks: dense chunk hits fused with chunks that provenance-back the kept edges
    dense_chunks = [c for c, _ in store.vector_search(tenant, "chunk", qvec, k=10)]
    edge_chunks = list(dict.fromkeys(e.chunk_id for e in sorted(pruned, key=lambda x: -x.weight)))
    fused = rrf([dense_chunks, edge_chunks])
    ranked = sorted(fused, key=fused.get, reverse=True)
    chunks = [c for c in (store.get_chunk(tenant, cid) for cid in ranked[:n_chunks]) if c]
    raw_chunks = [c for c in (store.get_chunk(tenant, cid) for cid in ranked[:10]) if c]

    ids = {seed for seed in seeds} | {x for e in pruned for x in (e.head, e.tail)}
    ents = {i: ent for i in ids if (ent := store.get_entity(tenant, i))}
    return Subgraph(seeds, pruned, chunks, ents, raw, raw_chunks, max_hops, hop_of)


def render_triples(sg: Subgraph) -> str:
    def nm(i: str) -> str:
        return sg.entities.get(i, {}).get("name", i)
    return "\n".join(f"- ({nm(e.head)}) -[{e.relation}]-> ({nm(e.tail)})  [Source: {e.doc_id} | {e.id}]" for e in
                     sorted(sg.edges, key=lambda x: -x.weight))


def render_chunks(chunks: list[dict]) -> str:
    return "\n\n".join(f"[Source: {c['doc_id']} | {c['id']}]\n{c['text']}" for c in chunks)


def render_baseline(sg: Subgraph) -> str:
    """What a non-optimised pipeline would inject: every traversed triple + all top-10 chunks."""
    def nm(i: str) -> str:
        return sg.entities.get(i, {}).get("name", i)
    t = "\n".join(f"- ({nm(e.head)}) -[{e.relation}]-> ({nm(e.tail)})  [Source: {e.doc_id} | {e.id}]" for e in sg.raw_edges)
    return t + "\n\n" + render_chunks(sg.raw_chunks)
