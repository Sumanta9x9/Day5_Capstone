"""Application service: owns the singletons and wires Engine <-> Observability <-> SRE <-> RCA.

Governance: this module never lets RCA touch runtime state. Only ``SREAgent`` mutates ``runtime``.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path

from ..adapters.telemetry import TelemetryStore
from ..agents.observability import ObservabilityAgent
from ..agents.rca import RCAAgent
from ..agents.runbook import Runbook
from ..agents.runtime import runtime
from ..agents.sre import SREAgent
from ..config import ROOT, settings
from ..adapters.graph_vector import DatastoreThrottled
from ..graph.llm import LLMRateLimited
from ..graph.workflow import Engine
from ..mcp_servers.gateway import gateway


class Service:
    def __init__(self) -> None:
        self.telemetry = TelemetryStore()
        self.runbook = Runbook()
        self.obs = ObservabilityAgent(self.telemetry)
        self.sre = SREAgent(self.telemetry, self.runbook, runtime)
        self.rca = RCAAgent(self.telemetry, self.runbook,
                            evidence_reader=lambda n: gateway.call("telemetry-store", "recent_traces", n=n)["traces"])
        self.engine = Engine()
        self._in_flight = 0
        self._n = 0
        self._lock = threading.Lock()
        self._last_scan = 0.0
        self._scanning = False

    def warmup(self) -> None:
        self.engine.emb.encode_query("warmup")

    # ----------------------------------------------------------------- incidents
    def process_incident(self, incident_id: str) -> dict:
        """Observability -> SRE; SRE escalates unknown incidents to RCA (proposal only, needs human approval)."""
        inc = self.telemetry.get_incident(incident_id)
        res = self.sre.handle(inc)
        if res.get("escalated"):
            self.rca.investigate(self.telemetry.get_incident(incident_id))
        return {**res, "incident": self.telemetry.get_incident(incident_id)}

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
            if r.get("escalated"):
                self.rca.investigate(self.telemetry.get_incident(r["incident_id"]))
            out.append(r)
        out += [self.process_incident(b["incident_id"]) for b in self.obs.check_thresholds()]
        return out

    # --------------------------------------------------------------------- query
    def query(self, query: str, tenant: str, max_hops: int | None, t_arrival: float | None = None) -> tuple[int, dict]:
        """``t_arrival`` (perf_counter) is taken when the request reaches the event loop, so queue wait for a worker
        thread is included in the recorded latency; otherwise the SRE agent is blind to saturation."""
        with self._lock:
            self._in_flight += 1
            inflight = self._in_flight
        t0 = t_arrival if t_arrival is not None else time.perf_counter()
        try:
            allow, reason = self.sre.circuit_breaker_check(inflight)
            if not allow:
                served = self._serve_cache_only(query, tenant, t0)
                if served:
                    return 200, served
                self._record_failure(query, tenant, t0, f"circuit_open:{reason}")
                return 503, {"error": "circuit_open", "reason": reason, "detail": "SRE circuit breaker active; no cached answer available"}
            try:
                st = self.engine.run(query, tenant, max_hops)
            except DatastoreThrottled as e:
                self._record_failure(query, tenant, t0, str(e))
                return 503, {"error": "datastore_throttled", "retry_after_ms": round(e.retry_after_ms),
                             "detail": "graph store request-unit budget exceeded; retry shortly"}
            except LLMRateLimited as e:
                self._record_failure(query, tenant, t0, "http_429")
                return 503, {"error": "rate_limited", "detail": "upstream model rate limit; retry shortly"}
            if reason == "half_open_probe":
                self.sre.report_probe_result(True)
            body = self._body(st, t0)
            self.obs.record(self._trace(st, tenant, query, body))
            self._maybe_scan()
            return 200, body
        finally:
            with self._lock:
                self._in_flight -= 1

    def _serve_cache_only(self, query: str, tenant: str, t0: float) -> dict | None:
        qvec = self.engine.emb.encode_query(query)
        val, sim = self.engine.cache.get(tenant, qvec)
        if val is None:
            return None
        ms = round((time.perf_counter() - t0) * 1000, 1)
        sg = val["sg"]
        body = {"answer": val["answer"], "citations": [], "blocked": False, "cache_hit": True, "insufficient_evidence": val["insufficient"],
                "subgraph": self._sub(sg), "degraded": "circuit_open_serving_cache", "trace_id": None,
                "metrics": {"latency_ms": ms, "stages": {"cache": ms}, "tokens": {"baseline": 0, "optimized": 0, "reduction_pct": 100.0},
                            "faithfulness": val["faithfulness"], "max_hops_used": runtime.max_hops}}
        body["trace_id"] = self.obs.record(self._trace({"cache_hit": True, "faithfulness": val["faithfulness"], "stage_ms": {"cache": ms},
                                                        "tokens": body["metrics"]["tokens"], "max_hops": runtime.max_hops, "model": "cache"},
                                                       tenant, query, body))
        return body

    def _record_failure(self, query: str, tenant: str, t0: float, err: str) -> None:
        self.obs.record({"tenant_id": tenant, "query_hash": hashlib.sha256(query.encode()).hexdigest()[:12], "ok": False,
                         "latency_ms": round((time.perf_counter() - t0) * 1000, 1), "error": err, "max_hops_used": runtime.max_hops,
                         "model": runtime.model})

    @staticmethod
    def _sub(sg) -> dict:
        return {"nodes": [{"id": i, "name": e.get("name", i), "type": e.get("type", "")} for i, e in sg.entities.items()],
                "edges": [{"id": e.id, "head": e.head, "relation": e.relation, "tail": e.tail, "weight": e.weight} for e in sg.edges]}

    def _body(self, st: dict, t0: float) -> dict:
        ms = round((time.perf_counter() - t0) * 1000, 1)
        if st.get("blocked"):
            return {"answer": st["answer"], "citations": [], "blocked": True, "block_reason": st.get("block_reason"), "cache_hit": False,
                    "insufficient_evidence": False, "subgraph": {"nodes": [], "edges": []}, "trace_id": None,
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
                "insufficient_evidence": bool(st.get("insufficient")), "subgraph": self._sub(sg), "trace_id": None,
                "metrics": {"latency_ms": ms, "stages": {**st.get("stage_ms", {}), "total": ms}, "tokens": st.get("tokens") or {},
                            "faithfulness": st.get("faithfulness"), "max_hops_used": st.get("max_hops") or runtime.max_hops,
                            "model": st.get("model"), "phi_findings": st.get("phi_findings", [])}}

    def _trace(self, st: dict, tenant: str, query: str, body: dict) -> dict:
        m = body["metrics"] if "metrics" in body else {}
        return {"tenant_id": tenant, "query_hash": hashlib.sha256(query.encode()).hexdigest()[:12], "ok": True,
                "blocked": bool(body.get("blocked")), "cache_hit": bool(body.get("cache_hit")), "latency_ms": m.get("latency_ms", 0.0),
                "stage_ms": m.get("stages", {}), "tokens": m.get("tokens", {}), "max_hops_used": m.get("max_hops_used"),
                "faithfulness": m.get("faithfulness"), "recall_proxy": st.get("recall_proxy"), "plan": st.get("plan"), "model": m.get("model") or st.get("model"),
                **({"error": st["error"]} if st.get("error") else {})}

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
