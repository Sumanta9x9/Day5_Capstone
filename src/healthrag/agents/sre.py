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
from .runbook import Runbook
from .runtime import RuntimeState

PERMITTED_ACTIONS = ("reduce_max_hops", "switch_fallback_model", "open_circuit_breaker", "serve_cache")


def split_actions(action: str) -> list[str]:
    return [a.strip() for a in action.split("+") if a.strip()]


class SREAgent:
    def __init__(self, store: TelemetryStore, runbook: Runbook, runtime: RuntimeState,
                 cooldown_s: float = 30.0, load_threshold: int = 8,
                 clock: Callable[[], float] = time.time) -> None:
        self.store, self.runbook, self.runtime = store, runbook, runtime
        self.cooldown_s, self.load_threshold, self.clock = cooldown_s, load_threshold, clock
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
        status = "resolved" if validated else "open"
        resolution = (f"Applied {'+'.join(applied)} per runbook {entry['id']}; "
                      f"validation {'passed' if validated else 'failed'}")
        self.store.add_handoff(iid, "SRE", "Observability",
                               {"summary": f"{resolution}. State: {snap}", "validated": validated})
        self.store.update_incident(iid, status=status, payload_patch={
            "agent_path": path, "resolution": resolution, "runbook_hit": True, "runbook_entry": entry["id"],
            "runbook_source": entry["source"], "applied_actions": applied, "expected_actions": actions,
            "adherent": applied == actions, "validation": {"passed": validated, "results": results, "state": snap},
            "resolved_at": self.clock() if validated else None})
        return {"incident_id": iid, "status": status, "action": "+".join(applied),
                "validated": validated, "escalated": False}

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
                    rt.set_max_hops(1)
                    self._audit(self._circuit_incident, "throttle_max_hops",
                                f"in_flight={in_flight} >= {self.load_threshold}",
                                {"from": self._throttled_from, "to": 1})
            elif self._throttled_from is not None:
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
