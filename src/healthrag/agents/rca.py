"""RCA agent: read-only investigator. Reads telemetry, writes proposals (pending_approval).

It holds no reference to the live runtime knobs. The only side effect on the runbook is
``approve_proposal``, which a human triggers.
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path

from ..adapters.telemetry import TelemetryStore
from ..config import settings
from .observability import ObservabilityAgent, is_cosmos_throttle, is_rate_limit
from .runbook import Runbook
from .runbook import runbook as default_runbook


class ProposalStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()

    def _load(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            return json.loads(self.path.read_text())
        except (json.JSONDecodeError, OSError):
            return []

    def _save(self, items: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, indent=2))
        tmp.replace(self.path)

    def list(self) -> list[dict]:
        with self._lock:
            return self._load()

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.list() if p["id"] == pid), None)

    def add(self, p: dict) -> None:
        with self._lock:
            items = self._load()
            items.append(p)
            self._save(items)

    def update(self, pid: str, **patch) -> dict | None:
        with self._lock:
            items = self._load()
            for p in items:
                if p["id"] == pid:
                    p.update(patch)
                    self._save(items)
                    return p
        return None


def _p95_all(traces: list[dict]) -> float:
    xs = sorted(float(t.get("latency_ms", 0)) for t in traces if not t.get("blocked"))
    return xs[max(0, int(0.95 * len(xs)) - 1)] if xs else 0.0


# Hypothesis library: (id, title, rationale, fix_action, fix_params, scoring over evidence features)
def _score_hypotheses(f: dict, kind: str) -> list[dict]:
    H = []

    def add(hid, title, why, score, action, params, fixtxt):
        H.append({"id": hid, "title": title, "rationale": why, "score": round(min(score, 0.99), 2),
                  "fix_action": action, "fix_params": params, "fix": fixtxt})

    rdrop = max(0.0, 0.90 - f["recall"]) if f["recall"] is not None else 0.0
    add("H-embedding-drift", "Embedding / index drift degrading retrieval quality",
        f"Recall proxy averages {f['recall']} (target 0.90) with {f['errors']} hard errors and "
        f"{f['anomalous']} anomalous traces: quality fell without failures, the signature of vector drift.",
        0.2 + rdrop * 1.5 + (0.2 if f["errors"] == 0 and rdrop > 0 else 0) + (0.15 if "drift" in kind else 0),
        "reduce_max_hops+serve_cache", {"to": 1},
        "Mitigate: cut traversal to 1 hop and serve cached answers; then re-embed and rebuild the HNSW index offline.")
    add("H-stale-cache", "Semantic cache serving stale or mismatched entries",
        f"Cache hit ratio {f['cache_hit_ratio']:.2f}; stale hits can mask or distort recall.",
        0.1 + (0.2 if f["cache_hit_ratio"] > 0.5 else 0.0) + (0.1 if rdrop > 0 else 0),
        "serve_cache", {}, "Mitigate: flush and re-warm the cache after validation.")
    add("H-hop-noise", "Wide graph traversal pulling noisy neighbours",
        f"Average hops used {f['avg_hops']}; deep traversal dilutes context when entry points are poor.",
        0.1 + (0.15 if f["avg_hops"] and f["avg_hops"] >= 2.5 else 0.0) + (0.1 if rdrop > 0 else 0),
        "reduce_max_hops", {"to": 1}, "Mitigate: reduce max_hops to 1.")
    add("H-provider-pressure", "Upstream LLM provider pressure",
        f"{f['n429']} rate-limit and {f['ncosmos']} datastore throttle errors in window.",
        0.05 + 0.1 * min(f["n429"] + f["ncosmos"], 5),
        "switch_fallback_model", {}, "Mitigate: switch to the fallback model.")
    # --- MCP and query-plan evidence (read from traces); only meaningful when traces carry plans (cache hits have none) ---
    if f["edges_scanned_avg"] is not None:
        add("H-mcp-timeout", "MCP tool timeouts or slow MCP calls stalling retrieval",
            f"{f['mcp_errors']} MCP call errors/timeouts in window; MCP time averages {f['mcp_ms_avg']} ms (max {f['mcp_ms_max']} ms) "
            f"of {f['retrieve_ms_avg']} ms retrieval.",
            0.05 + (0.55 if f["mcp_errors"] >= 3 else 0.0) + (0.2 if (f["mcp_ms_max"] or 0) > 1000 else 0.0),
            "serve_cache", {},
            "Mitigate: keep serving cache while the MCP server recovers. Human action: switch HRAG_MCP_TRANSPORT to in-process, "
            "restart the MCP server, raise its deadline or investigate its host.")
        wide = (f["edges_scanned_avg"] or 0) > 150 and (f["plan_latency_corr"] or 0) > 0.5
        add("H-wide-plan", "Wide query plans: traversal scans too many edges before pruning",
            f"Average {f['edges_scanned_avg']} edges scanned for {f['edges_kept_avg']} kept; edges scanned vs retrieval latency "
            f"correlation {f['plan_latency_corr']}.",
            0.1 + (0.5 if wide else 0.0), "reduce_max_hops", {"to": 1},
            "Mitigate: reduce max_hops to 1 so traversal scans fewer edges; consider lowering top-K per seed.")
    saturated = f["p95"] > settings.sre_p95_breach_ms and f["cache_hit_ratio"] >= 0.8 and f["errors"] == 0
    add("H-saturation", "Server saturation: requests queue for a free worker (cache hits are slow too)",
        f"P95 {f['p95']:.0f} ms vs budget {settings.sre_p95_breach_ms:.0f} ms while cache hit ratio is {f['cache_hit_ratio']:.2f} "
        f"and there are {f['errors']} errors: slow responses without graph/LLM work point at queueing, not retrieval.",
        0.15 + (0.6 if saturated else 0.0), "serve_cache", {},
        "Mitigate: keep serving cache and shed excess load. Reducing max_hops will NOT help (cached requests do not traverse the graph). "
        "Human action: scale out replicas or raise worker concurrency.")
    add("H-latency-load", "Load or slow retrieval driving latency",
        f"P95 latency {f['p95']:.0f} ms vs budget {settings.sre_p95_breach_ms:.0f} ms.",
        0.05 + (0.4 if f["p95"] > settings.sre_p95_breach_ms else 0.0),
        "reduce_max_hops", {"to": 1}, "Mitigate: reduce max_hops to 1.")
    if kind == "low_faithfulness" or (f["faith"] is not None and f["faith"] < settings.kpi_faithfulness):
        add("H-grounding", "Synthesis not grounded in retrieved evidence",
            f"Faithfulness {f['faith']} below {settings.kpi_faithfulness}.",
            0.3 + ((settings.kpi_faithfulness - f["faith"]) * 3 if f["faith"] is not None else 0),
            "reduce_max_hops+serve_cache", {"to": 1}, "Mitigate: shrink context (1 hop) and serve cache; review prompts.")
    return sorted(H, key=lambda h: -h["score"])


class RCAAgent:
    def __init__(self, store: TelemetryStore, runbook: Runbook | None = None,
                 proposals_path: Path | str | None = None, llm_enrich: bool | None = None,
                 evidence_reader=None) -> None:
        """``evidence_reader(n) -> list[trace]`` reads evidence through the MCP telemetry-store tool (wired in the API
        service); without it, or if the MCP call fails, RCA reads the store directly and says so in the report."""
        self.store = store
        self.evidence_reader = evidence_reader
        self.evidence_source = "direct store"
        self.runbook = runbook or default_runbook
        self.proposals = ProposalStore(Path(proposals_path) if proposals_path
                                       else Path(store.db_path).with_name("proposals.json"))
        self._llm = llm_enrich

    # ---------------- investigate ----------------
    def investigate(self, incident: dict) -> dict:
        iid, kind = incident["id"], incident["kind"]
        existing = next((p for p in self.proposals.list() if p["incident_id"] == iid), None)
        if existing:
            fresh = self.store.get_incident(iid) or {}
            return {"incident_id": iid, **(fresh.get("rca") or {}), "proposal": existing}
        # Reconstruct the window AROUND the incident (the most recent traces at or before it opened), not whatever is
        # recent now: by the time RCA runs, the failure may be over.
        its = float(incident.get("ts") or 0)
        pool = None
        if self.evidence_reader is not None:
            try:
                pool = self.evidence_reader(5000)
                self.evidence_source = "mcp-telemetry-store"
            except Exception as e:  # noqa: BLE001  the MCP read itself failed: that is evidence too
                self.evidence_source = f"direct store (MCP read failed: {type(e).__name__})"
        if pool is None:
            pool = self.store.recent_traces(5000)
        before = [t for t in pool if float(t.get("ts", 0)) <= its + 1.0] if its else pool
        traces = (before or pool)[: settings.sre_window]
        f = self._features(traces)
        hyps = _score_hypotheses(f, kind)
        for h in hyps:
            h["evidence"] = self._evidence_refs(h["id"], traces)
        top = hyps[0]
        handoffs = list(reversed(self.store.list_handoffs(iid)))
        report = self._report(incident, f, hyps, handoffs, traces)
        enrich = self._maybe_llm(incident, hyps)
        if enrich:
            report += f"\n## LLM enrichment (advisory)\n{enrich}\n"
        pid = "PROP-" + uuid.uuid4().hex[:8]
        proposal = {"id": pid, "incident_id": iid, "symptom": kind, "action": top["fix_action"],
                    "params": top["fix_params"], "fix": top["fix"], "rationale": top["rationale"],
                    "hypothesis": top["id"], "status": "pending_approval", "created": time.time()}
        self.proposals.add(proposal)
        path = list(incident.get("agent_path", []))
        if "RCA" not in path:
            path.append("RCA")
        rca = {"hypotheses": hyps, "report_md": report,
               "proposal": {"id": pid, "fix": top["fix"], "status": "pending_approval"}}
        self.store.add_handoff(iid, "RCA", "Human", {"summary": f"Proposal {pid} awaiting approval: {top['title']}"})
        self.store.update_incident(iid, payload_patch={"rca": rca, "agent_path": path})
        return {"incident_id": iid, **rca, "proposal": proposal}

    @staticmethod
    def _features(traces: list[dict]) -> dict:
        m = ObservabilityAgent._metrics(traces)
        hops = [t["max_hops_used"] for t in traces if t.get("max_hops_used") is not None]
        return {"recall": round(m["recall"], 3) if m["recall"] is not None else None,
                "faith": round(m["faithfulness"], 3) if m["faithfulness"] is not None else None,
                # worst of uncached P95 and all-served P95: a saturated server slows cache hits too
                "p95": max(m["p95_latency_ms"] or 0.0, _p95_all(traces)), "cache_hit_ratio": m["cache_hit_ratio"],
                "errors": sum(1 for t in traces if not t.get("ok", True)),
                "anomalous": sum(1 for t in traces if t.get("anomaly")),
                "n429": sum(1 for t in traces if is_rate_limit(t)),
                "ncosmos": sum(1 for t in traces if is_cosmos_throttle(t)),
                "avg_hops": round(sum(hops) / len(hops), 2) if hops else None, "n": len(traces),
                **RCAAgent._plan_features(traces)}

    @staticmethod
    def _plan_features(traces: list[dict]) -> dict:
        plans = [(t["plan"], (t.get("stage_ms") or {})) for t in traces if isinstance(t.get("plan"), dict)]
        avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else None
        scanned = [p["edges_scanned"] for p, _ in plans]
        rets = [sm.get("retrieve") for _, sm in plans]
        mcp = [sm.get("mcp") for _, sm in plans if sm.get("mcp") is not None]
        pairs = [(p["edges_scanned"], sm["retrieve"]) for p, sm in plans if sm.get("retrieve") is not None]
        corr = None
        if len(pairs) >= 5:
            xs, ys = [a for a, _ in pairs], [b for _, b in pairs]
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            sx = sum((x - mx) ** 2 for x in xs) ** 0.5
            sy = sum((y - my) ** 2 for y in ys) ** 0.5
            corr = round(sum((x - mx) * (y - my) for x, y in pairs) / (sx * sy), 2) if sx and sy else 0.0
        return {"edges_scanned_avg": avg(scanned), "edges_kept_avg": avg([p["edges_kept"] for p, _ in plans]),
                "retrieve_ms_avg": avg([r for r in rets if r is not None]), "mcp_ms_avg": avg(mcp),
                "mcp_ms_max": max(mcp) if mcp else None, "plan_latency_corr": corr,
                "mcp_errors": sum(1 for p, _ in plans if p.get("mcp_error"))}

    @staticmethod
    def _evidence_refs(hid: str, traces: list[dict]) -> dict:
        if hid == "H-embedding-drift":
            pick = sorted([t for t in traces if t.get("recall_proxy") is not None], key=lambda t: t["recall_proxy"])
        elif hid == "H-latency-load":
            pick = sorted(traces, key=lambda t: -float(t.get("latency_ms", 0)))
        elif hid == "H-provider-pressure":
            pick = [t for t in traces if t.get("error")]
        elif hid == "H-mcp-timeout":
            pick = sorted([t for t in traces if isinstance(t.get("plan"), dict)],
                          key=lambda t: (not t["plan"].get("mcp_error"), -(t.get("stage_ms") or {}).get("mcp", 0)))
        elif hid == "H-wide-plan":
            pick = sorted([t for t in traces if isinstance(t.get("plan"), dict)], key=lambda t: -t["plan"]["edges_scanned"])
        elif hid == "H-stale-cache":
            pick = [t for t in traces if t.get("cache_hit")]
        elif hid == "H-grounding":
            pick = sorted([t for t in traces if t.get("faithfulness") is not None], key=lambda t: t["faithfulness"])
        else:
            pick = sorted(traces, key=lambda t: -(t.get("max_hops_used") or 0))
        return {"trace_ids": [t["trace_id"] for t in pick[:5]], "n_traces_considered": len(traces)}

    def _report(self, inc, f, hyps, handoffs, traces) -> str:
        top = hyps[0]
        tl = [f"- {time.strftime('%H:%M:%S', time.gmtime(inc.get('ts', 0)))}Z incident {inc['id']} opened ({inc['kind']})"]
        tl += [f"- {time.strftime('%H:%M:%S', time.gmtime(h['ts']))}Z {h['from']} -> {h['to']}: {h.get('summary', '')}"
               for h in handoffs]
        anom = sorted(t["ts"] for t in traces if t.get("anomaly") or not t.get("ok", True))
        if anom:
            tl.insert(0, f"- {time.strftime('%H:%M:%S', time.gmtime(anom[0]))}Z first anomalous trace "
                         f"({len(anom)} anomalous in window)")
        ev = [f"- Window: {f['n']} traces; recall proxy {f['recall']}, faithfulness {f['faith']}, "
              f"P95 {f['p95']:.0f} ms, cache hit {f['cache_hit_ratio']:.2f}, errors {f['errors']}, "
              f"429s {f['n429']}, datastore throttles {f['ncosmos']}"]
        ev.append(f"- Evidence read via: {self.evidence_source}")
        if f.get("edges_scanned_avg") is not None:
            ev.append(f"- Query plans: {f['edges_scanned_avg']} edges scanned / {f['edges_kept_avg']} kept on average; "
                      f"edges-vs-retrieval-latency correlation {f['plan_latency_corr']}; MCP {f['mcp_ms_avg']} ms avg, "
                      f"{f['mcp_ms_max']} ms max, {f['mcp_errors']} MCP errors/timeouts")
        if inc.get("remediation_ineffective"):
            ev.append(f"- SRE's runbook remediation was applied but did NOT recover the SLO ({(inc.get('recovery') or {}).get('detail')})")
        ev += [f"- {h['id']}: traces {', '.join(h['evidence']['trace_ids']) or 'n/a'}" for h in hyps[:3]]
        hy = [f"{i}. **{h['title']}** (confidence {h['score']}): {h['rationale']}" for i, h in enumerate(hyps, 1)]
        return "\n".join([
            f"# RCA Report: {inc['id']} ({inc['kind']})", "",
            "## Summary", inc.get("summary", inc["kind"]), "",
            "## Timeline", *tl, "",
            "## Evidence", *ev, "",
            "## Hypotheses", *hy, "",
            "## Root cause", f"Most likely: {top['title']} (confidence {top['score']}). Not proven; "
            "based on telemetry correlation only.", "",
            "## Remediation", f"Proposed runbook entry: `{inc['kind']}` -> `{top['fix_action']}` "
            f"{top['fix_params']}. {top['fix']}", "",
            "## Rollback", "Remove the approved runbook entry and have SRE restore defaults "
            "(max_hops, model, circuit closed, load shed off).", "",
            "## Approval required",
            "Yes. This proposal is `pending_approval`. RCA never changes the live system; "
            "a human must approve, after which SRE applies it on recurrence.", ""])

    def _maybe_llm(self, incident, hyps) -> str | None:
        enabled = self._llm if self._llm is not None else (settings.llm_mode == "live")
        key = os.environ.get("OPENROUTER_API_KEY") or os.environ.get("HRAG_LLM_API_KEY")
        if not (enabled and key):
            return None
        try:
            import httpx
            r = httpx.post(settings.llm_base_url.rstrip("/") + "/chat/completions", timeout=settings.llm_timeout_s,
                           headers={"Authorization": f"Bearer {key}"},
                           json={"model": settings.llm_model, "temperature": 0.1, "messages": [
                               {"role": "user", "content": "In 3 sentences, comment on these ranked hypotheses for "
                                f"incident kind {incident['kind']}: " + json.dumps([h['title'] for h in hyps[:3]])}]})
            return r.json()["choices"][0]["message"]["content"].strip()
        except Exception:
            return None

    # ---------------- human decision ----------------
    def list_proposals(self) -> list[dict]:
        return self.proposals.list()

    def approve_proposal(self, proposal_id: str, reviewer: str) -> dict:
        p = self.proposals.get(proposal_id)
        if not p:
            raise KeyError(proposal_id)
        if p["status"] != "pending_approval":
            raise ValueError(f"proposal {proposal_id} is {p['status']}")
        entry = self.runbook.append_approved(
            {"symptom": p["symptom"], "action": p["action"], "params": p["params"], "proposal_id": proposal_id},
            approved_by=reviewer)
        self.proposals.update(proposal_id, status="approved", reviewer=reviewer, decided_at=time.time())
        self._sync_incident(p, "approved")
        return entry

    def reject_proposal(self, proposal_id: str, reviewer: str) -> dict:
        p = self.proposals.get(proposal_id)
        if not p:
            raise KeyError(proposal_id)
        if p["status"] != "pending_approval":
            raise ValueError(f"proposal {proposal_id} is {p['status']}")
        out = self.proposals.update(proposal_id, status="rejected", reviewer=reviewer, decided_at=time.time())
        self._sync_incident(p, "rejected")
        return out

    def _sync_incident(self, p: dict, status: str) -> None:
        inc = self.store.get_incident(p["incident_id"])
        if inc and inc.get("rca"):
            rca = dict(inc["rca"])
            rca["proposal"] = {**rca["proposal"], "status": status}
            self.store.update_incident(p["incident_id"], payload_patch={"rca": rca})
