"""Observability agent: structured traces, OpenTelemetry spans, rolling KPIs, incident raising.

Never persists raw query text: only ``query_hash``. Read-only with respect to runtime state.
"""
from __future__ import annotations

import hashlib
import math
import os
import time
import uuid

from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

from ..adapters.telemetry import TelemetryStore
from ..config import settings

_RAW_KEYS = ("query", "raw_query", "prompt", "question", "text")
KNOWN_KINDS = ("latency_spike", "rate_limit_429", "cosmos_throttle", "low_faithfulness")
SCENARIOS = ("latency_spike", "rate_limit_429", "cosmos_throttle", "unknown_embedding_drift")
MIN_EVENTS = 3  # count-based breaches need at least this many events in the window

# Local provider (not installed globally): console exporter only when HRAG_OTEL_CONSOLE=1.
_provider = TracerProvider(resource=Resource.create({"service.name": "healthrag"}))
if os.environ.get("HRAG_OTEL_CONSOLE") == "1":  # pragma: no cover
    from opentelemetry.sdk.trace.export import ConsoleSpanExporter, SimpleSpanProcessor
    _provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
_tracer = _provider.get_tracer("healthrag.observability")


def hash_query(q: str) -> str:
    return hashlib.sha256(q.encode("utf-8")).hexdigest()[:16]


def _p95(vals: list[float]) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    return float(s[min(len(s) - 1, math.ceil(0.95 * len(s)) - 1)])


def _mean(vals: list[float]) -> float | None:
    return sum(vals) / len(vals) if vals else None


def _err(t: dict) -> str:
    return str(t.get("error") or "").lower()


def is_cosmos_throttle(t: dict) -> bool:
    e = _err(t)
    return "cosmos" in e and ("429" in e or "throttl" in e or "requestratetoolarge" in e)


def is_rate_limit(t: dict) -> bool:
    e = _err(t)
    return not is_cosmos_throttle(t) and ("429" in e or "rate limit" in e or "rate_limit" in e)


class ObservabilityAgent:
    def __init__(self, store: TelemetryStore) -> None:
        self.store = store

    # ---------------- record ----------------
    def record(self, trace: dict) -> str:
        t = dict(trace)
        for k in _RAW_KEYS:  # privacy: never persist raw query text
            raw = t.pop(k, None)
            if raw is not None and not t.get("query_hash") and isinstance(raw, str):
                t["query_hash"] = hash_query(raw)
        t.setdefault("trace_id", uuid.uuid4().hex[:12])
        t.setdefault("ts", time.time())
        t.setdefault("tenant_id", settings.default_tenant)
        t.setdefault("ok", True)
        t.setdefault("blocked", False)
        t.setdefault("cache_hit", False)
        tid = self.store.add_trace(t)
        with _tracer.start_as_current_span("healthrag.query") as span:
            span.set_attribute("trace_id", tid)
            span.set_attribute("tenant_id", str(t["tenant_id"]))
            span.set_attribute("ok", bool(t["ok"]))
            span.set_attribute("blocked", bool(t["blocked"]))
            span.set_attribute("cache_hit", bool(t["cache_hit"]))
            span.set_attribute("latency_ms", float(t.get("latency_ms", 0.0)))
            if t.get("max_hops_used") is not None:
                span.set_attribute("max_hops_used", int(t["max_hops_used"]))
            if t.get("model"):
                span.set_attribute("model", str(t["model"]))
        return tid

    # ---------------- metrics ----------------
    @staticmethod
    def _metrics(traces: list[dict]) -> dict:
        served = [t for t in traces if not t.get("blocked")]
        uncached = [t for t in served if not t.get("cache_hit")]
        cached = [t for t in served if t.get("cache_hit")]
        red = [float(t["tokens"]["reduction_pct"]) for t in served
               if isinstance(t.get("tokens"), dict) and t["tokens"].get("reduction_pct") is not None]
        faith = [float(t["faithfulness"]) for t in served if t.get("faithfulness") is not None]
        rec = [float(t["recall_proxy"]) for t in served if t.get("recall_proxy") is not None]
        return {
            "n": len(traces), "n_served": len(served),
            "p95_latency_ms": _p95([float(t.get("latency_ms", 0)) for t in uncached]),
            "p95_latency_cache_ms": _p95([float(t.get("latency_ms", 0)) for t in cached]),
            # every served request, cached or not: a saturated server slows cache hits too (uncached-only P95 is 0 on cached traffic)
            "p95_latency_all_ms": _p95([float(t.get("latency_ms", 0)) for t in served]),
            "error_rate": (sum(1 for t in served if not t.get("ok", True)) / len(served)) if served else 0.0,
            "cache_hit_ratio": (len(cached) / len(served)) if served else 0.0,
            "avg_token_reduction": _mean(red),
            "faithfulness": _mean(faith), "n_faithfulness": len(faith),
            "recall": _mean(rec),
            "count_429": sum(1 for t in traces if is_rate_limit(t)),
            "count_cosmos_throttle": sum(1 for t in traces if is_cosmos_throttle(t)),
        }

    def rolling_metrics(self, window: int | None = None) -> dict:
        return self._metrics(self.store.recent_traces(window or settings.sre_window))

    # ---------------- thresholds ----------------
    ACTIVE = ("open", "mitigating", "escalated_rca")

    def _last_incident_ts(self, kind: str) -> float:
        return max((max(i["ts"], i.get("last_seen", 0.0)) for i in self.store.list_incidents(500) if i["kind"] == kind),
                   default=0.0)

    def _active_incident(self, kind: str) -> dict | None:
        return next((i for i in self.store.list_incidents(500) if i["kind"] == kind and i["status"] in self.ACTIVE), None)

    def check_thresholds(self, window: int | None = None) -> list[dict]:
        """Evaluate each kind over traces newer than that kind's last incident (no duplicate storms)."""
        traces = self.store.recent_traces(window or settings.sre_window)
        kinds: dict[str, tuple[list[dict], str, str, str]] = {}  # kind -> (evidence traces, sev, summary, detail)

        def sel(kind):  # traces newer than last incident of this kind
            lt = self._last_incident_ts(kind)
            return [t for t in traces if t.get("ts", 0) > lt]

        w = sel("latency_spike")
        m = self._metrics(w)
        # all served requests count, cached or not: a saturated server slows cache hits too
        p95_all = _p95([float(t.get("latency_ms", 0)) for t in w if not t.get("blocked")])
        worst = max(m["p95_latency_ms"] or 0.0, p95_all or 0.0)
        if m["n_served"] >= MIN_EVENTS and worst > settings.sre_p95_breach_ms:
            kinds["latency_spike"] = (w, "high",
                f"P95 latency {worst:.0f} ms exceeds {settings.sre_p95_breach_ms:.0f} ms", "")
        w = sel("rate_limit_429")
        ev = [t for t in w if is_rate_limit(t)]
        if len(ev) >= MIN_EVENTS:
            kinds["rate_limit_429"] = (ev, "medium", f"{len(ev)} upstream 429 rate-limit errors in window", "")
        w = sel("cosmos_throttle")
        ev = [t for t in w if is_cosmos_throttle(t)]
        if len(ev) >= MIN_EVENTS:
            kinds["cosmos_throttle"] = (ev, "high", f"{len(ev)} Cosmos DB throttling errors in window", "")
        w = sel("low_faithfulness")
        m = self._metrics(w)
        if m["n_faithfulness"] >= 10 and m["faithfulness"] is not None and m["faithfulness"] < settings.kpi_faithfulness:
            kinds["low_faithfulness"] = (w, "high",
                f"Rolling faithfulness {m['faithfulness']:.3f} below {settings.kpi_faithfulness}", "")
        # injected / custom anomaly kinds carried on traces
        custom: dict[str, list[dict]] = {}
        for t in traces:
            a = t.get("anomaly")
            if a and a not in KNOWN_KINDS:
                custom.setdefault(a, []).append(t)
        for a, ev in custom.items():
            lt = self._last_incident_ts(a)
            ev = [t for t in ev if t.get("ts", 0) > lt]
            if len(ev) >= MIN_EVENTS:
                kinds[a] = (ev, "medium", f"{len(ev)} anomalous traces flagged '{a}'", "")

        breaches = []
        for kind, (ev, sev, summary, _d) in kinds.items():
            active = self._active_incident(kind)
            if active:  # one open incident per kind: record the recurrence instead of opening another
                self.store.update_incident(active["id"], payload_patch={
                    "occurrences": int(active.get("occurrences", 1)) + 1, "last_seen": time.time(), "last_summary": summary})
                continue
            metrics = self._metrics(ev)
            evidence = {"trace_ids": [t["trace_id"] for t in ev[:10]], "metrics": metrics}
            inject_ids = sorted({t["inject_id"] for t in ev if t.get("inject_id")})
            iid = self.store.add_incident(kind, sev, {
                "summary": summary, "agent_path": ["Observability"], "evidence": evidence,
                "inject_ids": inject_ids, "audit": [], "detected_by": "Observability"})
            self.store.add_handoff(iid, "Observability", "SRE",
                                   {"summary": f"Raised {kind}: {summary}", "kind": kind})
            breaches.append({"kind": kind, "severity": sev, "summary": summary,
                             "metrics": metrics, "incident_id": iid})
        return breaches

    # ---------------- demo injection ----------------
    def inject(self, scenario: str) -> str:
        if scenario not in SCENARIOS:
            raise ValueError(f"unknown scenario {scenario!r}; expected one of {SCENARIOS}")
        inj = "inj-" + uuid.uuid4().hex[:6]
        base = time.time()
        n = 12
        for i in range(n):
            t = {"trace_id": f"{inj}-{i:02d}", "ts": base + i * 1e-3, "tenant_id": settings.default_tenant,
                 "query_hash": hash_query(f"synthetic-{scenario}-{i}"), "ok": True, "blocked": False,
                 "cache_hit": False, "latency_ms": 1200.0,
                 "stage_ms": {"guard": 5, "cache": 8, "retrieve": 400, "synthesize": 700, "verify": 80, "total": 1200},
                 "tokens": {"baseline": 4000, "optimized": 1900, "reduction_pct": 52.5},
                 "max_hops_used": 3, "faithfulness": 0.97, "recall_proxy": 0.93,
                 "model": settings.llm_model, "inject_id": inj, "synthetic": True}
            if scenario == "latency_spike":
                t["latency_ms"] = 4200.0 + 90 * i
                t["stage_ms"].update(retrieve=3300, total=t["latency_ms"])
            elif scenario == "rate_limit_429":
                t.update(ok=False, error="429 Too Many Requests from LLM provider (rate limit)", latency_ms=300.0)
            elif scenario == "cosmos_throttle":
                t.update(ok=False, error="CosmosDB 429 RequestRateTooLarge (throttled)", latency_ms=900.0)
            else:  # unknown_embedding_drift: retrieval quality silently degrades, no hard errors
                t.update(recall_proxy=0.42 - 0.01 * i, anomaly="unknown_embedding_drift",
                         embedding_cosine_mean=0.61, embedding_model_version="drifted")
            self.store.add_trace(t)
        kind = scenario
        for b in self.check_thresholds():
            if b["kind"] == kind:
                return b["incident_id"]
        # thresholds not crossed (e.g. window pollution): raise explicitly
        iid = self.store.add_incident(kind, "medium", {
            "summary": f"Injected scenario {scenario}", "agent_path": ["Observability"],
            "evidence": {"trace_ids": [f"{inj}-{i:02d}" for i in range(3)]},
            "inject_ids": [inj], "audit": [], "detected_by": "Observability"})
        self.store.add_handoff(iid, "Observability", "SRE", {"summary": f"Raised {kind}", "kind": kind})
        return iid
