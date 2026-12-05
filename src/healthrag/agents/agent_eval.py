"""Agent KPIs computed from real incidents, handoffs, traces and proposals ("n/a" when no data)."""
from __future__ import annotations

from pathlib import Path

from ..adapters.telemetry import TelemetryStore
from .rca import ProposalStore
from .sre import PERMITTED_ACTIONS, split_actions

NA = "n/a"


def _ratio(num: int, den: int):
    return round(num / den, 4) if den else NA


def evaluate_agents(store: TelemetryStore, proposals_path: Path | str | None = None) -> dict:
    incs = store.list_incidents(1000)
    handoffs = store.list_handoffs(n=5000)
    traces = store.recent_traces(5000)
    props = ProposalStore(Path(proposals_path) if proposals_path
                          else Path(store.db_path).with_name("proposals.json")).list()

    served = [t for t in traces if not t.get("blocked")]
    uptime = _ratio(sum(1 for t in served if t.get("ok", True)), len(served))
    mttrs = [i["resolved_at"] - i["ts"] for i in incs if i.get("status") == "resolved" and i.get("resolved_at")]
    system = {"uptime": uptime, "mttr_s": round(sum(mttrs) / len(mttrs), 4) if mttrs else NA,
              "incident_count": len(incs)}

    handled = [i for i in incs if "runbook_hit" in i]
    hits = [i for i in handled if i["runbook_hit"]]
    to_rca = {h["incident_id"] for h in handoffs if h["to"] == "RCA"}
    esc_ok = sum(1 for i in handled if (i["id"] in to_rca) == (not i["runbook_hit"]))

    def complete(i):
        a = i.get("audit", [])
        return bool(a) and all(all(e.get(k) not in (None, "") for k in ("who", "what", "when", "why")) for e in a) \
            and any(h["incident_id"] == i["id"] for h in handoffs)

    decided = [p for p in props if p["status"] in ("approved", "rejected")]
    actionable = [p for p in props if p.get("action") and p.get("rationale")
                  and all(a in PERMITTED_ACTIONS for a in split_actions(p["action"]))]
    process = {"runbook_adherence": _ratio(sum(1 for i in hits if i.get("adherent")), len(hits)),
               "escalation_correctness": _ratio(esc_ok, len(handled)),
               "audit_log_completeness": _ratio(sum(1 for i in handled if complete(i)), len(handled)),
               "human_approval_rate": _ratio(sum(1 for p in decided if p["status"] == "approved"), len(decided))}

    injected = {t["inject_id"] for t in traces if t.get("inject_id")}
    detected = {x for i in incs for x in i.get("inject_ids", [])}
    quality = {"rca_actionability": _ratio(len(actionable), len(props)),
               "false_positive_rate": _ratio(sum(1 for i in incs if i.get("false_positive")), len(incs)),
               "recall_of_incidents": _ratio(len(injected & detected), len(injected))}
    return {"system": system, "process": process, "quality": quality}
