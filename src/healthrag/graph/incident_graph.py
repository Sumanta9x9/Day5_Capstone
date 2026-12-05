"""The incident-handling LangGraph: Observability breach -> SRE -> (RCA -> human approval -> runbook).

A second compiled ``StateGraph`` next to the query graph. Governance is structural:

* ``sre_handle`` is the only node holding the SRE agent, the only actor allowed to change live runtime state.
* ``rca_investigate`` holds the RCA agent, which only reads telemetry and writes a ``pending_approval`` proposal.
* ``human_approval`` calls ``interrupt()``: the graph is paused (checkpointed) until a human resumes it with a decision via
  ``Command(resume=...)``; ``runbook_update`` then records the decision (approval writes the runbook; it does NOT change live state,
  SRE applies the approved entry when the incident recurs).
"""
from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, StateGraph
from langgraph.types import interrupt


class IState(TypedDict, total=False):
    incident_id: str
    kind: str
    entry_status: str
    sre_status: str
    escalated: bool
    proposal_id: str
    decision: str
    reviewer: str
    outcome: str
    runbook_entry: dict


INCIDENT_NODES = {
    "observe_breach": ("Observability: breach", "agent"), "sre_handle": ("SRE: runbook remediation", "agent"),
    "rca_investigate": ("RCA: investigate (read-only)", "agent"), "human_approval": ("Human approval (interrupt)", "human"),
    "runbook_update": ("Runbook update", "store"),
}
INCIDENT_EDGE_LABELS = {("observe_breach", "sre_handle"): "new incident", ("observe_breach", "rca_investigate"): "remediation ineffective",
                        ("sre_handle", "rca_investigate"): "unknown incident"}


def build_incident_graph(sre, rca, store, checkpointer=None):
    def observe_breach(s: IState) -> IState:
        inc = store.get_incident(s["incident_id"]) or {}
        return {"kind": inc.get("kind", ""), "entry_status": inc.get("status", "")}

    def r_entry(s: IState) -> str:
        return "rca_investigate" if s.get("entry_status") == "escalated_rca" else "sre_handle"

    def sre_handle(s: IState) -> IState:
        res = sre.handle(store.get_incident(s["incident_id"]))
        return {"sre_status": res["status"], "escalated": bool(res.get("escalated"))}

    def r_sre(s: IState) -> str:
        return "rca_investigate" if s.get("escalated") else "__end__"

    def rca_investigate(s: IState) -> IState:
        out = rca.investigate(store.get_incident(s["incident_id"]))
        return {"proposal_id": out["proposal"]["id"], "escalated": True}

    def human_approval(s: IState) -> IState:
        verdict = interrupt({"incident_id": s["incident_id"], "proposal_id": s["proposal_id"],
                             "ask": "approve or reject the RCA proposal"})
        return {"decision": verdict["decision"], "reviewer": verdict["reviewer"]}

    def runbook_update(s: IState) -> IState:
        pid, who = s["proposal_id"], s["reviewer"]
        try:
            if s["decision"] == "approve":
                entry = rca.approve_proposal(pid, who)
                return {"outcome": "approved", "runbook_entry": entry}
            rca.reject_proposal(pid, who)
            return {"outcome": "rejected"}
        except (KeyError, ValueError) as e:
            return {"outcome": f"stale:{type(e).__name__}"}

    g = StateGraph(IState)
    for name, fn in [("observe_breach", observe_breach), ("sre_handle", sre_handle), ("rca_investigate", rca_investigate),
                     ("human_approval", human_approval), ("runbook_update", runbook_update)]:
        g.add_node(name, fn)
    g.set_entry_point("observe_breach")
    g.add_conditional_edges("observe_breach", r_entry, {"sre_handle": "sre_handle", "rca_investigate": "rca_investigate"})
    g.add_conditional_edges("sre_handle", r_sre, {"rca_investigate": "rca_investigate", "__end__": END})
    g.add_edge("rca_investigate", "human_approval")
    g.add_edge("human_approval", "runbook_update")
    g.add_edge("runbook_update", END)
    return g.compile(checkpointer=checkpointer)


def describe_graph(drawable, meta: dict, edge_labels: dict, graph: str) -> dict:
    """Turn a compiled graph's ``get_graph()`` into the {nodes, edges} the DAG view renders (no hand-written edges)."""
    nodes = [{"id": nid, "label": meta.get(nid, (nid, "node"))[0], "kind": meta.get(nid, (nid, "node"))[1], "graph": graph}
             for nid in drawable.nodes if not nid.startswith("__")]
    edges = []
    for e in drawable.edges:
        if e.source.startswith("__") or e.target.startswith("__"):
            continue
        label = edge_labels.get((e.source, e.target)) or ""
        edges.append({"source": e.source, "target": e.target, "conditional": bool(e.conditional), **({"label": label} if label else {})})
    return {"nodes": nodes, "edges": edges}


def full_topology(query_graph) -> dict:
    """Both compiled graphs plus the one cross-graph link (a threshold breach starts the incident graph) and the Runbook store."""
    from .workflow import QUERY_EDGE_LABELS, QUERY_NODES
    q = describe_graph(query_graph.get_graph(), QUERY_NODES, QUERY_EDGE_LABELS, "query")
    ig = build_incident_graph(None, None, None)
    i = describe_graph(ig.get_graph(), INCIDENT_NODES, INCIDENT_EDGE_LABELS, "incident")
    extra_nodes = [{"id": "runbook", "label": "Runbook (store)", "kind": "store", "graph": "incident"}]
    extra_edges = [{"source": "observe", "target": "observe_breach", "label": "threshold breach", "conditional": False, "cross_graph": True},
                   {"source": "runbook", "target": "sre_handle", "label": "lookup", "conditional": False},
                   {"source": "runbook_update", "target": "runbook", "label": "approved entry", "conditional": False}]
    return {"nodes": q["nodes"] + i["nodes"] + extra_nodes, "edges": q["edges"] + i["edges"] + extra_edges}
