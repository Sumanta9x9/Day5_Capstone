"""SRE agent: the ONLY component allowed to change live runtime state.

Known incident (runbook hit) -> apply permitted action(s) via RuntimeState mutators, validate,
resolve, hand off, audit. Unknown incident -> escalate to RCA (which can only propose).
"""
from __future__ import annotations

import threading
import time
from typing import Callable

from ..adapters.telemetry import TelemetryStore
from ..config import settings
from .observability import MIN_EVENTS, ObservabilityAgent, _p95
from .runbook import Runbook
from .runtime import RuntimeState

PERMITTED_ACTIONS = ("reduce_max_hops", "switch_fallback_model", "open_circuit_breaker", "serve_cache")


def split_actions(action: str) -> list[str]:
    return [a.strip() for a in action.split("+") if a.strip()]


class SREAgent:
    def __init__(self, store: TelemetryStore, runbook: Runbook, runtime: RuntimeState,
                 cooldown_s: float = 30.0, load_threshold: int = 8,
                 clock: Callable[[], float] = time.time, validation_window_s: float = 15.0,
                 min_dwell_s: float = 10.0, circuit_after_failures: int = 2) -> None:
        self.store, self.runbook, self.runtime = store, runbook, runtime
        self.cooldown_s, self.load_threshold, self.clock = cooldown_s, load_threshold, clock
        self.validation_window_s, self.min_dwell_s = validation_window_s, min_dwell_s
        self.circuit_after_failures = circuit_after_failures
        self._throttled_at = 0.0
        self._failed_validations: list[float] = []
        self._lock = threading.RLock()
        self._probing = False
        self._circuit_incident: str | None = None
        self._throttled_from: int | None = None
        self.audit_log: list[dict] = []  # actions not tied to an incident

    # ---------------- audit ----------------
    def _audit(self, incident_id: str | None, what: str, why: str, params: dict | None = None) -> dict:
        entry = {"who": "SRE", "what": what, "when": self.clock(), "why": why, "params": params or {}}
        with self._lock:
            if incident_id:
                inc = self.store.get_incident(incident_id)
                if inc is not None:
                    audit = list(inc.get("audit", [])) + [entry]
                    self.store.update_incident(incident_id, payload_patch={"audit": audit})
                    return entry
            self.audit_log.append(entry)
        return entry

    # ---------------- remediation ----------------
    def _apply(self, action: str, params: dict) -> tuple[bool, str]:
        """Apply one permitted action via runtime mutators; return (validated, detail)."""
        rt = self.runtime
        if action == "reduce_max_hops":
            to = int(params.get("to", 1))
            rt.set_max_hops(to)
            ok = rt.max_hops == max(1, min(3, to))
            return ok, f"max_hops={rt.max_hops}"
        if action == "switch_fallback_model":
            rt.set_model(params.get("model") or settings.llm_fallback_model)
            return rt.model == (params.get("model") or settings.llm_fallback_model), f"model={rt.model}"
        if action == "open_circuit_breaker":
            rt.open_circuit(self.clock())
            return rt.circuit_open, f"circuit_open={rt.circuit_open}"
        if action == "serve_cache":
            rt.set_load_shed(True)
            return rt.load_shed, f"load_shed={rt.load_shed}"
        return False, f"action {action!r} not permitted"

    def handle(self, incident: dict) -> dict:
        iid = incident["id"]
        fresh = self.store.get_incident(iid) or incident
        kind = fresh["kind"]
        entry = self.runbook.lookup(kind)
        actions = split_actions(entry["action"]) if entry else []
        permitted = bool(entry) and all(a in PERMITTED_ACTIONS for a in actions)
        path = list(fresh.get("agent_path", ["Observability"]))
        if "SRE" not in path:
            path.append("SRE")

        if not permitted:
            why = (f"no runbook entry for '{kind}'" if not entry
                   else f"runbook action {entry['action']!r} contains non-permitted action")
            self._audit(iid, "escalate_to_rca", why)
            path.append("RCA")
            self.store.add_handoff(iid, "SRE", "RCA", {"summary": f"Unknown incident '{kind}': {why}. "
                                                       "Requesting root-cause analysis and a proposal."})
            self.store.update_incident(iid, status="escalated_rca", payload_patch={
                "agent_path": path, "runbook_hit": False, "escalated_at": self.clock()})
            return {"incident_id": iid, "status": "escalated_rca", "action": None, "escalated": True}

        applied, results = [], []
        for a in actions:
            params = entry.get("params", {}) if a == actions[0] or a == "reduce_max_hops" else {}
            ok, detail = self._apply(a, params)
            applied.append(a)
            results.append({"action": a, "validated": ok, "detail": detail})
            self._audit(iid, f"apply:{a}", f"runbook {entry['id']} for '{kind}' ({entry['source']})", params)
            if a == "open_circuit_breaker":
                self._circuit_incident = iid
        validated = all(r["validated"] for r in results)
        snap = self.runtime.snapshot()
        self._audit(iid, "validate", "post-remediation state check " + ("passed" if validated else "FAILED"),
                    {"results": results, "state": snap})
        synthetic = bool(fresh.get("inject_ids"))
        now = self.clock()
        if not validated:
            status = "open"
        elif synthetic:  # demo injection: there is no real traffic to re-measure, so the state check is all we can verify
            status = "resolved"
        else:  # real incident: the action applied, but the SLO must still be re-measured (validate_pending)
            status = "mitigating"
        resolution = (f"Applied {'+'.join(applied)} per runbook {entry['id']}; "
                      f"state check {'passed' if validated else 'failed'}"
                      + ("; awaiting SLO recovery check" if status == "mitigating" else ""))
        self.store.add_handoff(iid, "SRE", "Observability",
                               {"summary": f"{resolution}. State: {snap}", "validated": validated})
        baseline = (fresh.get("evidence") or {}).get("metrics") or {}
        self.store.update_incident(iid, status=status, payload_patch={
            "agent_path": path, "resolution": resolution, "runbook_hit": True, "runbook_entry": entry["id"],
            "runbook_source": entry["source"], "applied_actions": applied, "expected_actions": actions,
            "adherent": applied == actions, "validation": {"passed": validated, "results": results, "state": snap,
                                                           "kind": "state-only (synthetic)" if synthetic else "state"},
            "mitigating_since": now, "validate_after": now + self.validation_window_s,
            "baseline": {k: baseline.get(k) for k in ("p95_latency_ms", "p95_latency_all_ms", "error_rate", "count_429", "count_cosmos_throttle")},
            "resolved_at": now if status == "resolved" else None})
        return {"incident_id": iid, "status": status, "action": "+".join(applied),
                "validated": validated, "escalated": False}

    # ---------------- recovery validation ----------------
    def validate_pending(self) -> list[dict]:
        """Re-measure the SLO for every ``mitigating`` incident whose validation window has elapsed.

        Recovered -> ``resolved``. Not recovered -> ``ineffective``: escalate to RCA ("remediation ineffective").
        With too little traffic to judge, wait; after 3 windows resolve as unverified rather than hang forever.
        """
        out = []
        for inc in self.store.list_incidents(200):
            if inc["status"] == "mitigating" and self.clock() >= inc.get("validate_after", 0.0):
                r = self._validate(inc)
                if r:
                    out.append(r)
        return out

    @staticmethod
    def _recovered(kind: str, m: dict, post: list[dict]) -> tuple[bool, str]:
        served = [t for t in post if not t.get("blocked")]
        if kind == "latency_spike":
            worst = max(m["p95_latency_ms"] or 0.0, _p95([float(t.get("latency_ms", 0)) for t in served]))
            return worst <= settings.sre_p95_breach_ms, f"P95 {worst:.0f} ms vs SLO {settings.sre_p95_breach_ms:.0f} ms"
        if kind == "rate_limit_429":
            return m["count_429"] < MIN_EVENTS, f"{m['count_429']} upstream 429s after remediation"
        if kind == "cosmos_throttle":
            return m["count_cosmos_throttle"] < MIN_EVENTS, f"{m['count_cosmos_throttle']} datastore throttles after remediation"
        if kind == "low_faithfulness":
            f = m["faithfulness"]
            return (f is None or f >= settings.kpi_faithfulness), f"faithfulness {f}"
        n = sum(1 for t in post if t.get("anomaly") == kind)
        return n < MIN_EVENTS, f"{n} traces still flagged {kind!r}"

    def _validate(self, inc: dict) -> dict | None:
        iid, kind, now = inc["id"], inc["kind"], self.clock()
        since = float(inc.get("mitigating_since", 0.0))
        post = [t for t in self.store.recent_traces(settings.sre_window * 4) if t.get("ts", 0) > since]
        served = [t for t in post if not t.get("blocked")]
        if len(served) < MIN_EVENTS:
            if now < inc.get("validate_after", 0.0) + 2 * self.validation_window_s:
                return None  # not enough evidence yet
            self._audit(iid, "validate_recovery", "no traffic to judge recovery; resolved UNVERIFIED")
            self.store.update_incident(iid, status="resolved", payload_patch={
                "resolved_at": now, "recovery": {"verified": False, "reason": "insufficient traffic after remediation"}})
            return {"incident_id": iid, "status": "resolved", "verified": False}
        m = ObservabilityAgent._metrics(post)
        ok, detail = self._recovered(kind, m, post)
        bl = inc.get("baseline") or {}
        base = max(bl.get("p95_latency_ms") or 0.0, bl.get("p95_latency_all_ms") or 0.0)
        improvement = None
        if kind == "latency_spike" and base:
            improvement = round(100.0 * (1 - max(m["p95_latency_ms"], m["p95_latency_all_ms"]) / base), 1)
        recovery = {"verified": True, "recovered": ok, "detail": detail, "n_post": len(served), "improvement_pct": improvement,
                    "post": {k: m[k] for k in ("p95_latency_ms", "p95_latency_all_ms", "error_rate", "count_429", "count_cosmos_throttle")}}
        if ok:
            self._audit(iid, "validate_recovery", f"SLO recovered: {detail}", recovery)
            self.store.update_incident(iid, status="resolved", payload_patch={"resolved_at": now, "recovery": recovery})
            self.store.add_handoff(iid, "SRE", "Observability", {"summary": f"Recovery verified: {detail}", "validated": True})
            return {"incident_id": iid, "status": "resolved", "verified": True}
        # remediation did not work: say so, escalate, and consider opening the circuit
        self._audit(iid, "validate_recovery", f"remediation INEFFECTIVE: {detail}", recovery)
        path = list(inc.get("agent_path", [])) + (["RCA"] if "RCA" not in inc.get("agent_path", []) else [])
        self.store.add_handoff(iid, "SRE", "RCA", {"summary": f"Remediation ineffective for '{kind}' ({detail}). "
                                                   "Requesting root-cause analysis and a proposal."})
        self.store.update_incident(iid, status="escalated_rca", payload_patch={
            "agent_path": path, "remediation_ineffective": True, "recovery": recovery, "escalated_at": now,
            "resolution": f"Applied remediation did not recover the SLO ({detail})"})
        with self._lock:
            self._failed_validations = [t for t in self._failed_validations if now - t < 300.0] + [now]
            if len(self._failed_validations) >= self.circuit_after_failures and not self.runtime.circuit_open:
                self.runtime.open_circuit(now)
                self._circuit_incident = iid
                self._audit(iid, "open_circuit_breaker",
                            f"{len(self._failed_validations)} failed recovery validations within 5 min", {})
        return {"incident_id": iid, "status": "escalated_rca", "escalated": True, "verified": True}

    # ---------------- per-request guard ----------------
    def circuit_breaker_check(self, in_flight: int = 0) -> tuple[bool, str]:
        """Called by the API per request. Returns (allow, reason).

        - Under load (in_flight >= load_threshold): throttle max_hops 3->1 (audited), restored when load clears.
        - Circuit open: deny (serve cache) until cool-down elapses, then half-open: one probe is allowed;
          report its outcome with ``report_probe_result`` (success closes the circuit, failure re-opens).
        """
        with self._lock:
            rt = self.runtime
            if in_flight >= self.load_threshold:
                if rt.max_hops > 1:
                    self._throttled_from = rt.max_hops
                    self._throttled_at = self.clock()
                    rt.set_max_hops(1)
                    self._audit(self._circuit_incident, "throttle_max_hops",
                                f"in_flight={in_flight} >= {self.load_threshold}",
                                {"from": self._throttled_from, "to": 1})
            elif self._throttled_from is not None and self.clock() - self._throttled_at >= self.min_dwell_s:
                rt.set_max_hops(self._throttled_from)
                self._audit(self._circuit_incident, "restore_max_hops", "load cleared",
                            {"to": self._throttled_from})
                self._throttled_from = None
            if not rt.circuit_open:
                return True, "closed"
            opened = rt.circuit_opened_at or 0.0
            if self.clock() - opened >= self.cooldown_s:
                if self._probing:
                    return False, "half_open_probe_in_flight"
                self._probing = True
                self._audit(self._circuit_incident, "half_open_probe", "cool-down elapsed; allowing one probe")
                return True, "half_open_probe"
            return False, "circuit_open_serve_cache"

    def report_probe_result(self, ok: bool) -> str:
        with self._lock:
            if not self._probing:
                return "no_probe"
            self._probing = False
            if ok:
                self.runtime.close_circuit()
                self.runtime.set_load_shed(False)
                self._audit(self._circuit_incident, "close_circuit", "half-open probe succeeded")
                return "closed"
            self.runtime.open_circuit(self.clock())
            self._audit(self._circuit_incident, "reopen_circuit", "half-open probe failed")
            return "reopened"
