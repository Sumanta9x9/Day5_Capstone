"""Graph assembly: weighted edges, entity descriptions (level 1), communities (level 2),
and writing everything to the GraphVectorStore + building the three HNSW indexes."""
from __future__ import annotations

import hashlib
import logging
import math
import os
from collections import defaultdict

import networkx as nx

from ..adapters.graph_vector import Edge, GraphVectorStore
from ..config import settings
from .chunk import Chunk
from .embed import Embedder
from .extract import SYMMETRIC, Triple
from .normalize import Resolver

log = logging.getLogger(__name__)

# Prior reliability/importance of a relation type. Retrieval prunes to top-K edges by weight, so
# the interaction-bearing relations (the multi-hop backbone) outrank descriptive ones.
RELATION_PRIOR = {
    "contraindicated_with": 1.00, "inhibits": 0.95, "metabolised_by": 0.92, "requires_dose_adjustment": 0.90,
    "requires_prior_auth": 0.88, "interacts_with": 0.85, "governed_by": 0.80, "treats": 0.70,
    "applies_to": 0.60, "monitored_by": 0.55, "has_code": 0.30,
}
METHOD_RANK = {"table": 2, "llm": 1, "sentence": 0}


def edge_id(h: str, r: str, t: str) -> str:
    return "e:" + hashlib.sha1(f"{h}|{r}|{t}".encode()).hexdigest()[:12]


def build_edges(triples: list[Triple]) -> list[Edge]:
    """Merge duplicate triples. weight = prior(relation) * (1 + 0.25*(n_distinct_docs-1)) capped at 1.5x,
    so independent corroborating documents raise weight but overlap duplicates inside one doc do not."""
    groups: dict[tuple, list[Triple]] = defaultdict(list)
    for t in triples:
        h, tl = t.head, t.tail
        if t.relation in SYMMETRIC and h > tl:
            h, tl = tl, h
        groups[(h, t.relation, tl)].append(t)
    edges = []
    for (h, r, t), ts in groups.items():
        docs = {x.doc_id for x in ts}
        best = max(ts, key=lambda x: METHOD_RANK.get(x.method, 0))
        w = RELATION_PRIOR.get(r, 0.5) * min(1.5, 1 + 0.25 * (len(docs) - 1))
        edges.append(Edge(edge_id(h, r, t), h, r, t, round(w, 4), best.doc_id, best.provenance))
    return sorted(edges, key=lambda e: e.id)


def describe_entity(resolver: Resolver, eid: str, edges: list[Edge], k: int = 5) -> tuple[str, str]:
    """-> (stored description, embedding text). Embedding text adds top relations for retrieval."""
    e = resolver.entities[eid]
    desc = e["description"] or e["name"]
    top = sorted((x for x in edges if eid in (x.head, x.tail)), key=lambda x: -x.weight)[:k]
    facts = "; ".join(f"{_nm(resolver, x.head)} {x.relation.replace('_', ' ')} {_nm(resolver, x.tail)}" for x in top)
    alias = ", ".join(e["aliases"][:6])
    emb = f"{e['name']} ({e['type']}). {desc} Also known as: {alias}." + (f" Facts: {facts}." if facts else "")
    return desc, emb


def _nm(resolver: Resolver, eid: str) -> str:
    return resolver.entities[eid]["name"]


def detect_communities(entity_ids: list[str], edges: list[Edge], resolution: float = 1.0) -> list[list[str]]:
    g = nx.Graph()
    g.add_nodes_from(entity_ids)
    for e in edges:
        if g.has_node(e.head) and g.has_node(e.tail):
            g.add_edge(e.head, e.tail, weight=e.weight)
    if g.number_of_edges() == 0:
        return []
    comms = nx.algorithms.community.greedy_modularity_communities(g, weight="weight", resolution=resolution)
    return [sorted(c) for c in sorted(comms, key=lambda c: (-len(c), sorted(c)[0])) if len(c) >= 2]


def summarize_community(resolver: Resolver, members: list[str], edges: list[Edge], mode: str) -> str:
    ms = set(members)
    inner = sorted((e for e in edges if e.head in ms and e.tail in ms), key=lambda e: -e.weight)
    by_type: dict[str, list[str]] = defaultdict(list)
    for m in members:
        by_type[resolver.etype(m)].append(resolver.entities[m]["name"])
    parts = [f"{t}s: {', '.join(v)}" for t, v in sorted(by_type.items())]
    facts = "; ".join(f"{_nm(resolver, e.head)} {e.relation.replace('_', ' ')} {_nm(resolver, e.tail)}" for e in inner[:12])
    template = f"Community of {len(members)} related entities. {' | '.join(parts)}. Key relations: {facts}."
    if mode == "live" and os.environ.get("OPENROUTER_API_KEY"):
        try:
            from langchain_openai import ChatOpenAI
            llm = ChatOpenAI(model=settings.llm_model, base_url=settings.llm_base_url,
                             api_key=os.environ["OPENROUTER_API_KEY"], temperature=settings.extraction_temperature,
                             timeout=settings.llm_timeout_s)
            return llm.invoke("Write a 2-sentence factual summary of this clinical knowledge-graph community, "
                              "keeping drug, enzyme and policy names exact.\n" + template).content
        except Exception as ex:
            log.warning("live community summary failed (%s); using template", ex)
    return template


def write_graph(store: GraphVectorStore, tenant: str, resolver: Resolver, chunks: list[Chunk],
                triples: list[Triple], mode: str, embedder: Embedder | None = None) -> dict:
    embedder = embedder or Embedder()
    edges = build_edges(triples)
    # chunk -> entities must include every edge endpoint whose provenance is that chunk (bidirectional link)
    by_id = {c.id: c for c in chunks}
    for e in edges:
        c = by_id[e.chunk_id]
        for x in (e.head, e.tail):
            if x not in c.entity_ids:
                c.entity_ids.append(x)
    ent_ids = sorted({x for c in chunks for x in c.entity_ids} | {x for e in edges for x in (e.head, e.tail)})
    # level 1
    ent_texts = []
    for eid in ent_ids:
        e = resolver.entities[eid]
        desc, emb = describe_entity(resolver, eid, edges)
        store.upsert_entity(tenant, {"id": eid, "type": e["type"], "name": e["name"], "description": desc,
                                     "aliases": e["aliases"], "codes": e["codes"]})
        ent_texts.append(emb)
    for e in edges:
        store.upsert_edge(tenant, e)
    for c in chunks:
        store.upsert_chunk(tenant, c.as_dict())
    # level 2
    comms = detect_communities(ent_ids, edges)
    com_ids, com_texts = [], []
    for i, members in enumerate(comms):
        cid = f"community:{i:02d}"
        summary = summarize_community(resolver, members, edges, mode)
        store.upsert_community(tenant, {"id": cid, "summary": summary, "entity_ids": members})
        com_ids.append(cid)
        com_texts.append(summary)
    # three HNSW indexes
    store.build_vector_index(tenant, "entity", ent_ids, embedder.encode(ent_texts))
    store.build_vector_index(tenant, "community", com_ids, embedder.encode(com_texts))
    store.build_vector_index(tenant, "chunk", [c.id for c in chunks], embedder.encode([c.text for c in chunks]))
    return {"entity_ids": ent_ids, "edges": edges, "communities": len(comms)}
