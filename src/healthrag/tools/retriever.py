from __future__ import annotations

from typing import Annotated

from langchain_core.tools import InjectedToolArg, tool

from ..adapters.graph_vector import GraphVectorStore
from ..config import settings
from ..graph.retrieval import traverse
from ..optimize.pruning import prune_edges

_store: GraphVectorStore | None = None


def get_store() -> GraphVectorStore:
    global _store
    if _store is None:
        _store = GraphVectorStore()
    return _store


@tool
def multi_hop_subgraph_retriever(seed_entities: list[str], max_hops: int = 2,
                                 hospital_tenant_id: Annotated[str, InjectedToolArg] = "hospital_alpha") -> dict:
    """Traverse the tenant's knowledge graph 1-3 hops from canonical seed entity ids (e.g. 'drug:warfarin')
    and return the pruned top-K highest-weight triples per seed. Tenant-scoped; never crosses tenants.
    (The tenant is injected by the application, not chosen by the model.)"""
    hops = max(1, min(3, int(max_hops)))
    by_seed, hop_of, depth = traverse(get_store(), hospital_tenant_id, seed_entities, hops)
    edges = prune_edges(by_seed, settings.top_k_edges, depth)
    return {"seeds": seed_entities, "max_hops": hops,
            "edges": [{"id": e.id, "head": e.head, "relation": e.relation, "tail": e.tail, "weight": e.weight,
                       "doc_id": e.doc_id, "chunk_id": e.chunk_id} for e in edges]}
