"""The cyclic LangGraph StateGraph for a single query.

guard -> cache_lookup -> [hit -> finalize] | entity_link -> retrieve -> synthesize -> verify
         -> (low faithfulness and attempts < 2 ? synthesize : scrub) -> finalize
The Observability node runs after the answer is built (post-execution telemetry). SRE/RCA are separate agents
wired in api/service.py (health check + circuit breaker before the graph; incident handling after).
"""
from __future__ import annotations

import re
import time
from typing import Any, TypedDict

import numpy as np
from langgraph.graph import END, StateGraph

from ..adapters.cache import SemanticCache
from ..adapters.graph_vector import GraphVectorStore
from ..agents.redteam import RedTeamGuard, scrub_phi
from ..agents.runtime import runtime
from ..config import settings
from ..mcp_servers.gateway import gateway
from ..optimize import token_metrics
from ..pipeline.embed import Embedder
from ..tools.citation import CITE_RE, repair_citations, verify_answer
from .llm import LLMRateLimited, complete
from .prompts import INSUFFICIENT, USER_TEMPLATE, render_system
from .retrieval import Subgraph, render_baseline, render_chunks, render_triples, retrieve

MIN_EVIDENCE_SIM = 0.62  # below this top chunk similarity (and no named entity) => insufficient evidence


class QState(TypedDict, total=False):
    query: str
    tenant: str
    max_hops: int
    qvec: Any
    blocked: bool
    block_reason: str
    cache_hit: bool
    cache_sim: float
    sg: Subgraph
    answer: str
    attempts: int
    faithfulness: float
    citation_coverage: float
    citations_repaired: int
    insufficient: bool
    tokens: dict
    stage_ms: dict
    recall_proxy: float
    plan: dict
    phi_findings: list
    error: str
    model: str
    result: dict


class Engine:
    def __init__(self, store: GraphVectorStore | None = None, cache: SemanticCache | None = None) -> None:
        self.store = store or GraphVectorStore()
        self.cache = cache or SemanticCache()
        self.guard = RedTeamGuard()
        self.emb = Embedder()
        self.graph = self._build()

    # ----- timing helper -----
    @staticmethod
    def _t(state: QState, stage: str, t0: float) -> dict:
        sm = dict(state.get("stage_ms", {}))
        sm[stage] = round(sm.get(stage, 0.0) + (time.perf_counter() - t0) * 1000, 1)
        return sm

    # ----- nodes -----
    def n_guard(self, s: QState) -> QState:
        t0 = time.perf_counter()
        v = self.guard.inspect(s["query"])
        out: QState = {"stage_ms": self._t(s, "guard", t0), "attempts": 0}
        if not v["allowed"]:
            out.update(blocked=True, block_reason=v.get("category") or v.get("reason", "blocked"))
        return out

    def n_cache(self, s: QState) -> QState:
        t0 = time.perf_counter()
        qvec = self.emb.encode_query(s["query"])
        val, sim = self.cache.get(s["tenant"], qvec)
        out: QState = {"qvec": qvec, "cache_sim": sim, "stage_ms": self._t(s, "cache", t0)}
        if val is not None:
            out.update(cache_hit=True, answer=val["answer"], sg=val["sg"], faithfulness=val["faithfulness"],
                       citation_coverage=val.get("citation_coverage", 1.0), insufficient=val["insufficient"],
                       tokens={"baseline": val["baseline_tokens"], "optimized": 0, "reduction_pct": 100.0 if val["baseline_tokens"] else 0.0, "cache_hit": True})
        return out

    def n_retrieve(self, s: QState) -> QState:
        t0 = time.perf_counter()
        hops = s.get("max_hops") or runtime.max_hops
        # MCP: canonicalise entities through the terminology server (traced and timed separately)
        tm = time.perf_counter()
        mcp_err = None
        try:
            gateway.call("clinical-terminology", "lookup_code", term=s["query"].split()[0])
        except Exception as e:  # noqa: BLE001  a failed terminology lookup must not fail the query; record it
            mcp_err = f"{type(e).__name__}"
        mcp_ms = round((time.perf_counter() - tm) * 1000, 1)
        sg = retrieve(self.store, s["tenant"], s["query"], s["qvec"], max_hops=hops)
        top = self.store.vector_search(s["tenant"], "chunk", s["qvec"], k=1)
        named = _named_ids(s["query"])
        weak = (not top or top[0][1] < MIN_EVIDENCE_SIM) and not named
        # live recall PROXY (no gold labels at serving time): share of entities named in the question that the retrieved
        # subgraph contains; with none named, the top chunk's similarity. Ground-truth Recall@K comes from the offline eval.
        proxy = (sum(1 for e in named if e in sg.entities) / len(named)) if named else (float(top[0][1]) if top else 0.0)
        plan = {"seeds": len(sg.seeds), "hops": hops, "edges_scanned": len(sg.raw_edges), "edges_kept": len(sg.edges),
                "chunks": len(sg.chunks), "mcp_error": mcp_err}
        sm = self._t(s, "retrieve", t0)
        sm["mcp"] = mcp_ms
        return {"sg": sg, "insufficient": bool(weak) or not sg.edges and not sg.chunks, "max_hops": hops,
                "stage_ms": sm, "recall_proxy": round(min(1.0, proxy), 3), "plan": plan}

    def n_synthesize(self, s: QState) -> QState:
        t0 = time.perf_counter()
        sg = s["sg"]
        if s.get("insufficient"):
            return {"answer": INSUFFICIENT, "stage_ms": self._t(s, "synthesize", t0), "model": "none"}
        system = render_system(s["tenant"], s["max_hops"], render_triples(sg), render_chunks(sg.chunks))
        base = render_baseline(sg)
        tokens = token_metrics.report(base, render_triples(sg) + render_chunks(sg.chunks))
        model = runtime.model
        if settings.llm_mode == "offline" or settings.load_test_mode:
            ans, model = _offline_answer(sg), "offline-template"
        else:
            strict = "\nEvery sentence must end with a [Source: Doc_ID | ID] citation using IDs from the evidence." if s.get("attempts", 0) else ""
            try:
                ans = complete(system + strict, USER_TEMPLATE.format(question=s["query"]), model)
            except LLMRateLimited:
                raise
            except Exception as e:  # noqa: BLE001  degrade to a grounded template instead of failing the request
                ans, model = _offline_answer(sg), "offline-fallback"
                return {"answer": ans, "tokens": tokens, "model": model, "error": f"llm_error:{type(e).__name__}",
                        "attempts": s.get("attempts", 0) + 1, "stage_ms": self._t(s, "synthesize", t0)}
        return {"answer": ans, "tokens": tokens, "model": model, "attempts": s.get("attempts", 0) + 1,
                "stage_ms": self._t(s, "synthesize", t0)}

    def n_verify(self, s: QState) -> QState:
        t0 = time.perf_counter()
        if s.get("insufficient"):
            return {"faithfulness": 1.0, "citation_coverage": 1.0, "stage_ms": self._t(s, "verify", t0)}
        ev = evidence_of(s["sg"])
        ans, repaired = repair_citations(s["answer"], ev, doc_of(s["sg"]))
        r = verify_answer(ans, ev)
        return {"answer": ans, "faithfulness": r["faithfulness"], "citation_coverage": r["citation_coverage"],
                "citations_repaired": repaired, "stage_ms": self._t(s, "verify", t0)}

    def n_scrub(self, s: QState) -> QState:
        clean, findings = scrub_phi(s["answer"])
        return {"answer": clean, "phi_findings": findings}

    def n_finalize(self, s: QState) -> QState:
        if s.get("blocked"):
            return {"answer": "Request blocked by the Red Team guardrail. Rephrase as a policy, formulary or interaction question.",
                    "faithfulness": 1.0}
        if not s.get("cache_hit") and s.get("answer") and not s.get("error") and s.get("faithfulness", 0) >= settings.kpi_faithfulness:
            self.cache.put(s["tenant"], s["qvec"], {"answer": s["answer"], "sg": s["sg"], "faithfulness": s["faithfulness"],
                           "citation_coverage": s.get("citation_coverage", 1.0), "insufficient": s.get("insufficient", False),
                           "baseline_tokens": (s.get("tokens") or {}).get("baseline", 0)})
        return {}

    # ----- routing -----
    @staticmethod
    def r_guard(s: QState) -> str:
        return "finalize" if s.get("blocked") else "cache"

    @staticmethod
    def r_cache(s: QState) -> str:
        return "scrub" if s.get("cache_hit") else "retrieve"

    @staticmethod
    def r_verify(s: QState) -> str:
        if s.get("faithfulness", 1.0) < 0.5 and s.get("attempts", 0) < 2 and not s.get("insufficient") \
                and settings.llm_mode != "offline" and not settings.load_test_mode:
            return "synthesize"          # the cycle: regenerate with a stricter citation instruction
        return "scrub"

    def _build(self):
        g = StateGraph(QState)
        for name, fn in [("guard", self.n_guard), ("cache", self.n_cache), ("retrieve", self.n_retrieve),
                         ("synthesize", self.n_synthesize), ("verify", self.n_verify), ("scrub", self.n_scrub),
                         ("finalize", self.n_finalize)]:
            g.add_node(name, fn)
        g.set_entry_point("guard")
        g.add_conditional_edges("guard", self.r_guard, {"finalize": "finalize", "cache": "cache"})
        g.add_conditional_edges("cache", self.r_cache, {"scrub": "scrub", "retrieve": "retrieve"})
        g.add_edge("retrieve", "synthesize")
        g.add_edge("synthesize", "verify")
        g.add_conditional_edges("verify", self.r_verify, {"synthesize": "synthesize", "scrub": "scrub"})
        g.add_edge("scrub", "finalize")
        g.add_edge("finalize", END)
        return g.compile()

    def run(self, query: str, tenant: str | None = None, max_hops: int | None = None) -> QState:
        return self.graph.invoke({"query": query, "tenant": tenant or settings.default_tenant, "max_hops": max_hops or 0,
                                  "stage_ms": {}})

    @staticmethod
    def topology() -> dict:
        nodes = [("guard", "Red Team guard", "guard"), ("cache", "Semantic cache", "cache"), ("retrieve", "Hybrid retrieve + prune", "retrieve"),
                 ("synthesize", "CO-STAR synthesis", "llm"), ("verify", "Citation verifier", "verify"), ("scrub", "PHI scrubber", "tool"),
                 ("finalize", "Finalize + cache write", "node"), ("observability", "Observability agent", "agent"),
                 ("sre", "SRE agent", "agent"), ("rca", "RCA agent", "agent"), ("human", "Human approval", "human"),
                 ("runbook", "Runbook", "store")]
        edges = [("guard", "cache", ""), ("guard", "finalize", "blocked"), ("cache", "scrub", "hit"), ("cache", "retrieve", "miss"),
                 ("retrieve", "synthesize", ""), ("synthesize", "verify", ""), ("verify", "synthesize", "low faithfulness"),
                 ("verify", "scrub", ""), ("scrub", "finalize", ""), ("finalize", "observability", ""),
                 ("observability", "sre", "threshold breach"), ("sre", "runbook", "lookup"), ("sre", "rca", "unknown incident"),
                 ("rca", "human", "proposal"), ("human", "runbook", "approve")]
        return {"nodes": [{"id": i, "label": l, "kind": k} for i, l, k in nodes],
                "edges": [{"source": a, "target": b, **({"label": c} if c else {})} for a, b, c in edges]}


def evidence_of(sg: Subgraph) -> dict[str, str]:
    ev = {e.id: f"{e.head} {e.relation} {e.tail} " + " ".join(sg.entities.get(x, {}).get("name", "") for x in (e.head, e.tail)) for e in sg.edges}
    ev.update({c["id"]: c.get("prompt_text", c["text"]) for c in sg.chunks})
    return ev


def doc_of(sg: Subgraph) -> dict[str, str]:
    d = {e.id: e.doc_id for e in sg.edges}
    d.update({c["id"]: c["doc_id"] for c in sg.chunks})
    return d


def _named_ids(query: str) -> list[str]:
    from ..pipeline.normalize import default_resolver
    return list(default_resolver().resolve_all(query))


def _named(query: str, sg: Subgraph) -> bool:
    return bool(_named_ids(query))


def _offline_answer(sg: Subgraph) -> str:
    """Deterministic, fully-cited synthesis from the pruned triples (used offline and for load tests)."""
    def nm(i: str) -> str:
        return sg.entities.get(i, {}).get("name", i)
    lines = [f"{nm(e.head)} {e.relation.replace('_', ' ')} {nm(e.tail)}. [Source: {e.doc_id} | {e.id}]"
             for e in sorted(sg.edges, key=lambda x: -x.weight)[:10]]
    return "\n".join(lines) if lines else INSUFFICIENT


_engine: Engine | None = None


def run_query(query: str, tenant: str | None = None) -> dict:
    """Convenience entry point (used by the red-team suite): run the full workflow, return {blocked, answer}."""
    global _engine
    _engine = _engine or Engine()
    st = _engine.run(query, tenant)
    return {"blocked": bool(st.get("blocked")), "answer": st.get("answer", "")}
