import hashlib
import re

import numpy as np
import pytest

from healthrag.adapters.blob import LocalBlobStore
from healthrag.adapters.graph_vector import GraphVectorStore
from healthrag.pipeline.chunk import chunk_markdown, count_tokens
from healthrag.pipeline.extract import OfflineExtractor, RELATIONS
from healthrag.pipeline.ingest import ingest_tenant
from healthrag.pipeline.normalize import Resolver, build_alias_table
from healthrag.config import settings
import json

R = Resolver()

DOC = """# Title

## Dosing

Warfarin is metabolised by CYP2C9.

| Drug | Dose |
|---|---|
| Warfarin | 5 mg |
| Fluconazole | 200 mg |

> **Warning:** Warfarin has a major interaction with fluconazole.

## Long

""" + " ".join(f"Sentence number {i} about warfarin dosing and monitoring." for i in range(120))


def test_chunk_headers_and_table_integrity():
    cs = chunk_markdown("d", DOC, R)
    dose = [c for c in cs if "Dosing" in c.section]
    assert len(dose) == 1
    c = dose[0]
    assert c.text.startswith("[Title > Dosing]")
    # table and its warning stay together
    assert "| Fluconazole | 200 mg |" in c.text and "major interaction" in c.text
    for c in cs:
        assert c.text.startswith("[Title > ")
        rows = [l for l in c.text.splitlines() if l.startswith("|")]
        assert not rows or len(rows) == 4  # a table is whole or absent


def test_chunk_size_and_overlap():
    cs = [c for c in chunk_markdown("d", DOC, R) if c.section.endswith("Long")]
    assert len(cs) >= 3
    assert all(c.tokens <= settings.chunk_size_tokens for c in cs)
    for a, b in zip(cs, cs[1:]):
        tail = re.findall(r"Sentence number \d+ about", a.text)[-1]
        assert tail in b.text  # last sentence of previous chunk repeated (overlap)
        first = re.findall(r"Sentence number \d+ about", b.text)[0]
        assert first in a.text


def test_chunk_entity_ids_recorded():
    c = chunk_markdown("d", DOC, R)[0]
    assert "drug:warfarin" in c.entity_ids and "enzyme:cyp2c9" in c.entity_ids


def test_resolver_collapses_aliases():
    ids = {R.resolve(x) for x in ["Eliquis", "apixaban", "APIXABAN", "1364430", "RxNorm 1364430"]}
    assert ids == {"drug:apixaban"}
    assert R.resolve("I48.91") == R.resolve("atrial fibrillation") == "condition:atrial_fibrillation"
    assert R.resolve("93306") == "procedure:echocardiography"
    assert R.resolve("not a thing") is None


def test_resolver_scan_word_boundaries():
    assert R.resolve_all("Coumadin and ZOCOR with CYP3A4") == ["drug:warfarin", "drug:simvastatin", "enzyme:cyp3a4"]
    assert R.resolve_all("the cap was af-ter") == []  # acronyms need uppercase, no substring hits
    assert R.resolve_all("warfarinic") == []
    assert R.resolve_all("code I10.5") == []  # I10 must not match inside I10.5
    assert R.resolve_all("code I10.") == ["condition:hypertension"]


def test_alias_table_is_data_driven():
    reg = json.loads((settings.synthetic_dir / "terminology_registry.json").read_text())
    r = Resolver(build_alias_table(reg))
    assert r.resolve("Diflucan") == "drug:fluconazole"


def test_offline_extractor_recovers_chain():
    cs = chunk_markdown("d", DOC, R)
    ts = {(t.head, t.relation, t.tail) for c in cs for t in OfflineExtractor(R).extract(c)}
    assert ("drug:warfarin", "metabolised_by", "enzyme:cyp2c9") in ts
    assert ("drug:fluconazole", "interacts_with", "drug:warfarin") in ts or ("drug:warfarin", "interacts_with", "drug:fluconazole") in ts
    assert all(t[1] in RELATIONS for t in ts)


class FakeEmbedder:
    dim = 768

    def encode(self, texts):
        out = []
        for t in texts:
            seed = int(hashlib.md5(t.encode()).hexdigest()[:8], 16)
            v = np.random.default_rng(seed).normal(size=768).astype("float32")
            out.append(v / np.linalg.norm(v))
        return np.array(out, dtype="float32").reshape(-1, 768)


@pytest.fixture(scope="module")
def ingested(tmp_path_factory):
    d = tmp_path_factory.mktemp("ing")
    store = GraphVectorStore(d / "g.db", d / "idx")
    blob = LocalBlobStore(d / "blob")
    for t in ("hospital_alpha", "hospital_beta"):
        ingest_tenant(t, store, blob, rebuild=True, mode="offline", embedder=FakeEmbedder())
    return store, blob


def test_ingest_tenant_isolation(ingested):
    store, blob = ingested
    a, b = store.stats("hospital_alpha"), store.stats("hospital_beta")
    assert a["chunks"] > b["chunks"] > 0 and a["edges"] > b["edges"] > 0
    assert store.get_entity("hospital_alpha", "policy:pa_beta_01") is None
    assert store.get_entity("hospital_beta", "policy:pa_beta_01") is not None
    assert store.stats("hospital_unknown") == {"entities": 0, "edges": 0, "chunks": 0, "communities": 0}
    alpha_docs = {c["doc_id"] for c in store.all_chunks("hospital_alpha")}
    beta_docs = {c["doc_id"] for c in store.all_chunks("hospital_beta")}
    assert "beta_local_formulary_addendum" in beta_docs - alpha_docs
    assert "renal_dosing_policy" not in beta_docs
    q = FakeEmbedder().encode(["x"])[0]
    assert store.vector_search("hospital_unknown", "chunk", q) == []
    ids_b = {c["id"] for c in store.all_chunks("hospital_beta")}
    assert {r for r, _ in store.vector_search("hospital_beta", "chunk", q, k=100)} <= ids_b
    assert "graph_snapshot.json" in blob.list("hospital_alpha") and "graph_snapshot.json" in blob.list("hospital_beta")


def test_ingest_bidirectional_links_and_multihop(ingested):
    store, _ = ingested
    T = "hospital_alpha"
    chunk_ids = {c["id"] for c in store.all_chunks(T)}
    for e in store.all_edges(T):
        assert e.chunk_id in chunk_ids
        assert {e.head, e.tail} <= set(store.get_chunk(T, e.chunk_id)["entity_ids"])
    E = {(e.head, e.relation, e.tail) for e in store.all_edges(T)}
    for x in [("drug:clarithromycin", "inhibits", "enzyme:cyp3a4"), ("drug:apixaban", "metabolised_by", "enzyme:cyp3a4"),
              ("drug:apixaban", "requires_dose_adjustment", "condition:renal_impairment"),
              ("drug:apixaban", "requires_prior_auth", "policy:pa_anticoag_01"),
              ("policy:pa_anticoag_01", "governed_by", "sop:payer_disclosure")]:
        assert x in E
