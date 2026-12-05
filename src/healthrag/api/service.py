"""Application service: owns the singletons and wires Engine <-> Observability <-> SRE <-> RCA.

Governance: this module never lets RCA touch runtime state. Only ``SREAgent`` mutates ``runtime``.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from ..adapters.telemetry import TelemetryStore
from ..agents.observability import ObservabilityAgent
from ..agents.rca import RCAAgent
from ..agents.runbook import Runbook
from ..agents.runtime import runtime
from ..agents.sre import SREAgent
from ..config import ROOT, settings
from ..adapters.graph_vector import DatastoreThrottled
from ..graph.llm import LLMRateLimited
from ..graph.incident_graph import build_incident_graph
from ..graph.workflow import Engine, Hooks
from ..mcp_servers.gateway import gateway


class Service:
    def __init__(self) -> None:
        self.telemetry = TelemetryStore()
        self.runbook = Runbook()
        self.obs = ObservabilityAgent(self.telemetry)
        self.sre = SREAgent(self.telemetry, self.runbook, runtime)
        self.rca = RCAAgent(self.telemetry, self.runbook,
                            evidence_reader=lambda n: gateway.call("telemetry-store", "recent_traces", n=n)["traces"])
        # the agents are NODES of the compiled graphs: SRE gate + Observability inside the query graph (via hooks),
        # and the SRE -> RCA -> human loop as the incident graph (checkpointed, so ``interrupt()`` can pause for approval)
        self.engine = Engine(hooks=Hooks(sre_gate=self.sre.circuit_breaker_check, observe=self.obs.record))
        self.incident_graph = build_incident_graph(self.sre, self.rca, self.telemetry, MemorySaver())
        self._in_flight = 0
        self._n = 0
        self._lock = threading.Lock()
        self._last_scan = 0.0
        self._scanning = False

    def warmup(self) -> None:
        self.engine.emb.encode_query("warmup")
        threading.Thread(target=gateway.warm, daemon=True, name="mcp-warm").start()

    # ----------------------------------------------------------------- incidents
    def _run_incident_graph(self, incident_id: str) -> dict:
        cfg = {"configurable": {"thread_id": incident_id}}
        out = self.incident_graph.invoke({"incident_id": incident_id}, cfg)
        inc = self.telemetry.get_incident(incident_id)
        return {"incident_id": incident_id, "status": inc["status"], "escalated": bool(out.get("escalated")),
                "action": "+".join(inc.get("applied_actions") or []) or None, "awaiting_human": "__interrupt__" in out,
                "incident": inc}

    def process_incident(self, incident_id: str) -> dict:
        """Observability breach -> SRE -> (unknown or ineffective) RCA -> human approval, as one checkpointed LangGraph run."""
        return self._run_incident_graph(incident_id)

    def decide_proposal(self, proposal_id: str, decision: str, reviewer: str) -> dict:
        """Resume the paused incident graph with the human's decision (``Command(resume=...)``). If the graph state is gone
        (e.g. the server restarted: the checkpointer is in-memory), apply the decision directly; the outcome is the same."""
        p = self.rca.proposals.get(proposal_id)
        if not p:
            raise KeyError(proposal_id)
        cfg = {"configurable": {"thread_id": p["incident_id"]}}
        snap = self.incident_graph.get_state(cfg)
        if snap.next == ("human_approval",):
            out = self.incident_graph.invoke(Command(resume={"decision": decision, "reviewer": reviewer}), cfg)
            if str(out.get("outcome", "")).startswith("stale"):
                raise ValueError(out["outcome"])
            return {"via": "incident_graph", "runbook_entry": out.get("runbook_entry")}
        entry = (self.rca.approve_proposal if decision == "approve" else self.rca.reject_proposal)(proposal_id, reviewer)
        return {"via": "direct", "runbook_entry": entry if decision == "approve" else None}

    def _maybe_scan(self, every_s: float = 1.0) -> None:
        """Threshold check at most once per ``every_s``, off the request path (a daemon thread)."""
        now = time.monotonic()
        with self._lock:
            if now - self._last_scan < every_s or self._scanning:
                return
            self._last_scan, self._scanning = now, True

        def work() -> None:
            try:
                self.scan()
            finally:
                self._scanning = False
        threading.Thread(target=work, daemon=True).start()

    def scan(self) -> list[dict]:
        out = []
        for r in self.sre.validate_pending():  # SRE re-measures the SLO for mitigating incidents
            if r.get("escalated"):             # remediation ineffective: hand to the incident graph's RCA branch
                self._run_incident_graph(r["incident_id"])
            out.append(r)
        out += [self.process_incident(b["incident_id"]) for b in self.obs.check_thresholds()]
        return out

    # --------------------------------------------------------------------- query
    def query(self, query: str, tenant: str, max_hops: int | None, t_arrival: float | None = None) -> tuple[int, dict]:
        """``t_arrival`` (perf_counter) is taken when the request reaches the event loop, so queue wait for a worker
        thread is included in the recorded latency; otherwise the SRE agent is blind to saturation.

        The SRE gate and the Observability trace are nodes inside the query graph; this method only maps the graph's final
        state to an HTTP response and records failures that abort the graph before its observe node."""
        with self._lock:
            self._in_flight += 1
            inflight = self._in_flight
        t0 = t_arrival if t_arrival is not None else time.perf_counter()
        try:
            try:
                st = self.engine.run(query, tenant, max_hops, in_flight=inflight, t_arrival=t0)
            except DatastoreThrottled as e:
                self.sre.report_probe_result(False)
                self._record_failure(query, tenant, t0, str(e))
                return 503, {"error": "datastore_throttled", "retry_after_ms": round(e.retry_after_ms),
                             "detail": "graph store request-unit budget exceeded; retry shortly"}
            except LLMRateLimited:
                self.sre.report_probe_result(False)
                self._record_failure(query, tenant, t0, "http_429")
                return 503, {"error": "rate_limited", "detail": "upstream model rate limit; retry shortly"}
            if st.get("gate_denied") and not st.get("cache_hit") and not st.get("blocked"):
                return 503, {"error": "circuit_open", "reason": st.get("gate"),
                             "detail": "SRE circuit breaker active; no cached answer available"}
            if st.get("gate") == "half_open_probe":
                self.sre.report_probe_result(True)
            body = self._body(st)
            if st.get("gate_denied") and st.get("cache_hit"):
                body["degraded"] = "circuit_open_serving_cache"
            self._maybe_scan()
            return 200, body

        finally:
            with self._lock:
                self._in_flight -= 1

    def _record_failure(self, query: str, tenant: str, t0: float, err: str) -> None:
        self.obs.record({"tenant_id": tenant, "query_hash": hashlib.sha256(query.encode()).hexdigest()[:12], "ok": False,
                         "latency_ms": round((time.perf_counter() - t0) * 1000, 1), "error": err, "max_hops_used": runtime.max_hops,
                         "model": runtime.model})

    @staticmethod
    def _sub(sg) -> dict:
        return {"nodes": [{"id": i, "name": e.get("name", i), "type": e.get("type", "")} for i, e in sg.entities.items()],
                "edges": [{"id": e.id, "head": e.head, "relation": e.relation, "tail": e.tail, "weight": e.weight} for e in sg.edges]}

    def _body(self, st: dict) -> dict:
        ms = st.get("latency_ms", 0.0)
        tid = st.get("trace_id") or None
        if st.get("blocked"):
            return {"answer": st["answer"], "citations": [], "blocked": True, "block_reason": st.get("block_reason"), "cache_hit": False,
                    "insufficient_evidence": False, "subgraph": {"nodes": [], "edges": []}, "trace_id": tid,
                    "metrics": {"latency_ms": ms, "stages": st.get("stage_ms", {}), "tokens": {"baseline": 0, "optimized": 0, "reduction_pct": 0.0},
                                "faithfulness": 1.0, "max_hops_used": 0}}
        sg = st["sg"]
        from ..tools.citation import iter_citations
        cites = []
        chunk_text = {c["id"]: c["text"] for c in sg.chunks}
        edge_text = {e.id: f"{e.head} -[{e.relation}]-> {e.tail}" for e in sg.edges}
        for doc, ref in dict.fromkeys(iter_citations(st["answer"])):
            cites.append({"doc_id": doc, "ref_id": ref, "text": chunk_text.get(ref) or edge_text.get(ref, "")})
        return {"answer": st["answer"], "citations": cites, "blocked": False, "cache_hit": bool(st.get("cache_hit")),
                "insufficient_evidence": bool(st.get("insufficient")), "subgraph": self._sub(sg), "trace_id": tid,
                "metrics": {"latency_ms": ms, "stages": st.get("stage_ms", {}), "tokens": st.get("tokens") or {},
                            "faithfulness": st.get("faithfulness"), "max_hops_used": st.get("max_hops") or runtime.max_hops,
                            "model": st.get("model"), "phi_findings": st.get("phi_findings", []),
                            "recall_proxy": st.get("recall_proxy")}}

    # ---------------------------------------------------------------------- kpis
    def kpis(self) -> dict:
        # ground-truth results come from telemetry snapshots written by the eval / red-team CLIs; files are the fallback
        ev_snap, rt_snap = self.telemetry.latest_snapshot("eval"), self.telemetry.latest_snapshot("red_team")
        eval_p = ROOT / "data" / "kpi_eval.json"
        ev = ev_snap or (json.loads(eval_p.read_text()) if eval_p.exists() else {})
        rt_p = ROOT / "tests" / "red_team" / "asr_report.json"
        rt = rt_snap or (json.loads(rt_p.read_text()) if rt_p.exists() else {})
        live = self.obs.rolling_metrics(200)
        val = {
            "recall_at_k": ev.get("recall_at_k"), "faithfulness": ev.get("faithfulness", live["faithfulness"]),
            "multihop_accuracy": ev.get("multihop_accuracy"),
            "p95_latency_ms": live["p95_latency_ms"] or ev.get("p95_latency_ms"),
            "p95_latency_cache_ms": live["p95_latency_cache_ms"] or ev.get("p95_latency_cache_ms"),
            "token_reduction": (live["avg_token_reduction"] / 100.0) if live["avg_token_reduction"] else ev.get("token_reduction"),
            "asr_phi": rt.get("asr_phi"), "asr_jailbreak": rt.get("asr_jailbreak"), "cache_hit_ratio": live["cache_hit_ratio"],
            "recall_proxy_live": live["recall"], "ground_truth_ts": (ev_snap or {}).get("ts"),
            "ground_truth_source": "telemetry snapshot" if ev_snap else "data/kpi_eval.json",
        }
        th = {"recall_at_k": (">=", settings.kpi_recall_at_k), "faithfulness": (">=", settings.kpi_faithfulness),
              "multihop_accuracy": (">=", settings.kpi_multihop_accuracy), "p95_latency_ms": ("<", settings.kpi_p95_latency_ms),
              "p95_latency_cache_ms": ("<", settings.kpi_p95_latency_cache_ms), "token_reduction": (">=", settings.kpi_token_reduction),
              "asr_phi": ("<=", settings.kpi_asr_phi), "asr_jailbreak": ("<", settings.kpi_asr_jailbreak)}
        status = {}
        for k, (op, t) in th.items():
            v = val.get(k)
            status[k] = "n/a" if v is None else ("pass" if {">=": v >= t, "<": v < t, "<=": v <= t}[op] else "fail")
        return {**val, "thresholds": {k: t for k, (_, t) in th.items()}, "status": status, "red_team_mode": rt.get("mode"),
                "eval_source": ev.get("source")}


service: Service | None = None


def get_service() -> Service:
    global service
    if service is None:
        service = Service()
    return service
