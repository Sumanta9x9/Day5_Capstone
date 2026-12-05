"""Ingestion entry point.  python -m healthrag.pipeline.ingest [--tenant T] [--rebuild] [--mode offline|live]

Steps: upload docs to BlobStore -> read back -> render (FHIR JSON -> text) -> chunk (entity-aware)
-> extract triples -> resolve/normalise -> embed 3 levels -> write store + HNSW -> snapshot graph JSON.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import time
from pathlib import Path

from ..adapters.blob import LocalBlobStore
from ..adapters.graph_vector import GraphVectorStore
from ..config import settings
from .chunk import chunk_markdown
from .embed import Embedder
from .extract import extract_triples
from .index import write_graph
from .normalize import Resolver, default_resolver

log = logging.getLogger(__name__)

SKIP_DOCS = {"terminology_registry.json"}  # alias source, not a clinical document
_ALPHA_ALL = None  # None -> every synthetic doc except hospital_beta-only docs
TENANT_DOCS: dict[str, list[str] | None] = {
    "hospital_alpha": None,
    "hospital_beta": ["formulary_anti_infective_cns_gi.md", "cyp450_inhibition_table.md", "hipaa_privacy_sop.md",
                      "disha_consent_sop.md", "beta_local_formulary_addendum.md"],
}
BETA_ONLY = {"beta_local_formulary_addendum.md"}


def upload_synthetic(tenant: str, blob: LocalBlobStore, synthetic_dir: Path | None = None) -> list[str]:
    d = Path(synthetic_dir or settings.synthetic_dir)
    names = TENANT_DOCS.get(tenant)
    if names is None:
        names = sorted(p.name for p in d.iterdir() if p.is_file() and p.name not in BETA_ONLY)
    for n in names:
        blob.put(tenant, n, (d / n).read_bytes())
    return names


def render_json_doc(name: str, raw: bytes) -> str:
    """FHIR-style JSON -> markdown text (headed sections of sentences) so it chunks like other docs."""
    obj = json.loads(raw)
    lines = [f"# {Path(name).stem.replace('_', ' ').title()}", ""]

    def strings(o, key=""):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("resourceType", "id", "system"):
                    continue
                yield from strings(v, k)
        elif isinstance(o, list):
            for v in o:
                yield from strings(v, key)
        elif isinstance(o, str):
            yield key, o

    for ent in obj.get("entry", [obj]):
        res = ent.get("resource", ent)
        items = list(strings(res))
        title = next((v for k, v in items if k in ("title", "display")), res.get("id", "resource"))
        lines += [f"## {res.get('resourceType', 'Resource')}: {title}", ""]
        for k, v in items:
            lines.append(v if v.endswith(".") else f"{k}: {v}.")
        lines.append("")
    return "\n".join(lines)


def load_docs(tenant: str, blob: LocalBlobStore) -> dict[str, str]:
    docs = {}
    for n in blob.list(tenant):
        if n in SKIP_DOCS or not n.endswith((".md", ".json")):
            continue
        raw = blob.get(tenant, n)
        docs[Path(n).stem] = render_json_doc(n, raw) if n.endswith(".json") else raw.decode()
    return docs


def ingest_tenant(tenant: str, store: GraphVectorStore | None = None, blob: LocalBlobStore | None = None,
                  rebuild: bool = False, mode: str | None = None, embedder=None,
                  resolver: Resolver | None = None, synthetic_dir: Path | None = None) -> dict:
    t0 = time.time()
    store = store or GraphVectorStore()
    blob = blob or LocalBlobStore()
    resolver = resolver or default_resolver()
    mode = mode or settings.llm_mode
    if mode == "live" and not os.environ.get("OPENROUTER_API_KEY"):
        log.warning("live mode without OPENROUTER_API_KEY: using offline extraction")
        mode = "offline"
    if not rebuild and store.stats(tenant)["chunks"] > 0:
        return {"tenant": tenant, "skipped": True, "stats": store.stats(tenant)}
    store.clear_tenant(tenant)
    upload_synthetic(tenant, blob, synthetic_dir)
    docs = load_docs(tenant, blob)
    chunks = [c for doc_id, text in docs.items() for c in chunk_markdown(doc_id, text, resolver)]
    triples = extract_triples(chunks, mode, resolver)
    info = write_graph(store, tenant, resolver, chunks, triples, mode, embedder)
    snap = {"tenant": tenant, "entities": [store.get_entity(tenant, e) for e in info["entity_ids"]],
            "edges": [e.__dict__ for e in store.all_edges(tenant)]}
    blob.put_json(tenant, "graph_snapshot.json", snap)
    return {"tenant": tenant, "skipped": False, "docs": len(docs), "chunks": len(chunks), "triples": len(triples),
            "stats": store.stats(tenant), "seconds": round(time.time() - t0, 1)}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tenant", help="single tenant; default ingests hospital_alpha and hospital_beta")
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--mode", choices=["offline", "live"], default=None)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    store, blob, emb = GraphVectorStore(), LocalBlobStore(), Embedder()
    for t in ([a.tenant] if a.tenant else list(TENANT_DOCS)):
        r = ingest_tenant(t, store, blob, a.rebuild, a.mode, emb)
        print(json.dumps(r))
        print(t, "stats:", store.stats(t))


if __name__ == "__main__":
    main()
