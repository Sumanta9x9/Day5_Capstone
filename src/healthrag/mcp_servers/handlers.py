"""Pure handler functions behind the three MCP servers (tenant-scoped; used in-process and over stdio)."""
from __future__ import annotations

import json

from ..adapters.graph_vector import GraphVectorStore
from ..adapters.telemetry import TelemetryStore
from ..config import settings
from ..graph.retrieval import traverse
from ..optimize.pruning import prune_edges
from ..pipeline.normalize import default_resolver

_store: GraphVectorStore | None = None
_tele: TelemetryStore | None = None


def store() -> GraphVectorStore:
    global _store
    _store = _store or GraphVectorStore()
    return _store


def tele() -> TelemetryStore:
    global _tele
    _tele = _tele or TelemetryStore()
    return _tele


# ---- mcp-clinical-terminology ------------------------------------------------
def terminology_lookup(term: str) -> dict:
    """Resolve a brand/generic name, RxNorm or ICD-10 code to its canonical node id."""
    r = default_resolver()
    eid = r.resolve(term)
    if not eid:
        return {"term": term, "entity_id": None}
    ent = store().get_entity(settings.default_tenant, eid) or {}
    return {"term": term, "entity_id": eid, "type": r.etype(eid), "name": ent.get("name"),
            "codes": ent.get("codes", {}), "aliases": ent.get("aliases", [])}


# ---- mcp-azure-cosmos-graph (local SQLite/hnswlib stand-in) --------------------
def graph_subgraph(hospital_tenant_id: str, seed_entities: list[str], max_hops: int = 2) -> dict:
    hops = max(1, min(3, int(max_hops)))
    by_seed, _, depth = traverse(store(), hospital_tenant_id, seed_entities, hops)
    edges = prune_edges(by_seed, settings.top_k_edges, depth)
    return {"edges": [{"id": e.id, "head": e.head, "relation": e.relation, "tail": e.tail, "weight": e.weight,
                       "doc_id": e.doc_id, "chunk_id": e.chunk_id} for e in edges]}


def graph_neighbors(hospital_tenant_id: str, entity_id: str) -> dict:
    return {"entity": store().get_entity(hospital_tenant_id, entity_id),
            "edges": [e.__dict__ for e in store().edges_of(hospital_tenant_id, entity_id)]}


# ---- mcp-telemetry-store -----------------------------------------------------
def telemetry_recent(n: int = 20) -> dict:
    return {"traces": tele().recent_traces(n)}


def telemetry_incidents(n: int = 20) -> dict:
    return {"incidents": tele().list_incidents(n)}


TOOLS = {
    "clinical-terminology": {"lookup_code": terminology_lookup},
    "azure-cosmos-graph": {"subgraph": graph_subgraph, "neighbors": graph_neighbors},
    "telemetry-store": {"recent_traces": telemetry_recent, "incidents": telemetry_incidents},
}
