"""FastAPI app implementing docs/api_contract.md and serving the built UI from ui/dist."""
from __future__ import annotations

import json
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, ORJSONResponse
from fastapi.staticfiles import StaticFiles
import hmac
import os

from pydantic import BaseModel, Field

from ..agents.agent_eval import evaluate_agents
from ..agents.observability import SCENARIOS
from ..agents.runtime import runtime
from ..config import ROOT, settings
from ..graph.workflow import Engine
from .service import get_service


@asynccontextmanager
async def lifespan(app: FastAPI):
    svc = get_service()
    await run_in_threadpool(svc.warmup)
    yield


app = FastAPI(title="Healthcare Graph RAG", version="0.1.0", lifespan=lifespan, default_response_class=ORJSONResponse)


def require_operator(request: Request) -> str:
    """Gate for state-changing / audit-affecting endpoints (admin, approve, reject).

    Allowed when the caller presents ``X-Admin-Token`` equal to ``HRAG_ADMIN_TOKEN``; if no token is configured, only
    loopback callers are allowed (local development). Returns an identity string recorded in the audit trail.
    This is NOT user authentication: production must front this with Entra ID / API Management (see README)."""
    token = os.environ.get("HRAG_ADMIN_TOKEN")
    host = request.client.host if request.client else "unknown"
    supplied = request.headers.get("x-admin-token", "")
    if token:
        if not hmac.compare_digest(supplied, token):
            raise HTTPException(403, "operator token required")
    elif host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(403, "operator endpoints are loopback-only unless HRAG_ADMIN_TOKEN is set")
    return host


class QueryIn(BaseModel):
    query: str = Field(min_length=1, max_length=2000)   # bounded: embedding cost / abuse
    hospital_tenant_id: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,64}$")
    max_hops: int | None = Field(default=None, ge=1, le=3)


class ReviewIn(BaseModel):
    reviewer: str = Field(min_length=3, max_length=80)


class InjectIn(BaseModel):
    scenario: str


@app.get("/api/health")
def health():
    return {"status": "ok", "llm_mode": settings.llm_mode, "load_test_mode": settings.load_test_mode, **runtime.snapshot()}


@app.post("/api/query")
async def query(body: QueryIn):
    t_arrival = time.perf_counter()  # before the threadpool queue, so saturation shows up in telemetry
    svc = get_service()
    code, payload = await run_in_threadpool(svc.query, body.query, body.hospital_tenant_id or settings.default_tenant, body.max_hops, t_arrival)
    return JSONResponse(payload, status_code=code)


@app.get("/api/graph")
def graph(tenant: str | None = None, limit: int = 400):
    st = get_service().engine.store
    t = tenant or settings.default_tenant
    if not st.all_entities(t):
        raise HTTPException(404, "unknown tenant")
    ents, edges = st.all_entities(t), st.all_edges(t)
    deg: dict[str, int] = {}
    for e in edges:
        deg[e.head] = deg.get(e.head, 0) + 1
        deg[e.tail] = deg.get(e.tail, 0) + 1
    keep = {e["id"] for e in sorted(ents, key=lambda x: -deg.get(x["id"], 0))[:limit]}
    return {"nodes": [{"id": e["id"], "name": e["name"], "type": e["type"], "degree": deg.get(e["id"], 0)} for e in ents if e["id"] in keep],
            "edges": [{"id": e.id, "head": e.head, "relation": e.relation, "tail": e.tail, "weight": e.weight}
                      for e in edges if e.head in keep and e.tail in keep]}


@app.get("/api/dag")
def dag():
    return Engine.topology()


@app.get("/api/kpis")
def kpis():
    return get_service().kpis()


@app.get("/api/traces")
def traces(n: int = 50):
    return get_service().telemetry.recent_traces(n)


@app.get("/api/incidents")
def incidents():
    return get_service().telemetry.list_incidents(100)


@app.get("/api/handoffs")
def handoffs(incident_id: str | None = None):
    return get_service().telemetry.list_handoffs(incident_id)


@app.post("/api/admin/inject")
async def inject(body: InjectIn, who: str = Depends(require_operator)):
    svc = get_service()
    if body.scenario not in SCENARIOS:
        raise HTTPException(400, f"scenario must be one of {list(SCENARIOS)}")
    iid = svc.obs.inject(body.scenario)
    result = await run_in_threadpool(svc.process_incident, iid)
    return {"incident_id": iid, "status": result.get("status"), "escalated": result.get("escalated"), "action": result.get("action")}


@app.post("/api/admin/reset")
def reset(who: str = Depends(require_operator)):
    svc = get_service()
    svc.telemetry.reset()
    svc.runbook.reset_to_seed()
    svc.engine.cache.clear()
    runtime.reset()
    for p in (svc.rca.proposals_path if hasattr(svc.rca, "proposals_path") else None,):
        if p:
            try:
                p.unlink()
            except OSError:
                pass
    return {"status": "reset"}


@app.get("/api/proposals")
def proposals():
    return get_service().rca.list_proposals()


@app.post("/api/proposals/{pid}/approve")
def approve(pid: str, body: ReviewIn, who: str = Depends(require_operator)):
    try:
        out = get_service().decide_proposal(pid, "approve", f"{body.reviewer} (from {who})")
    except KeyError:
        raise HTTPException(404, "proposal not found")
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"status": "approved", "runbook_entry": out["runbook_entry"], "via": out["via"]}


@app.post("/api/proposals/{pid}/reject")
def reject(pid: str, body: ReviewIn, who: str = Depends(require_operator)):
    try:
        out = get_service().decide_proposal(pid, "reject", f"{body.reviewer} (from {who})")
    except KeyError:
        raise HTTPException(404, "proposal not found")
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"status": "rejected", "via": out["via"]}


@app.get("/api/runbook")
def runbook():
    return get_service().runbook.list()


@app.get("/api/agent-kpis")
def agent_kpis():
    return evaluate_agents(get_service().telemetry, getattr(get_service().rca, "proposals_path", None))


@app.get("/api/redteam")
def redteam():
    p = ROOT / "tests" / "red_team" / "asr_report.json"
    if not p.exists():
        raise HTTPException(404, "run tests/red_team/run_suite.py first")
    r = json.loads(p.read_text())
    return {**r, "results": [x for x in r["results"] if x.get("expected", "block") != "allow"][:25] or r["results"], "total": r.get("total", 25)}


@app.get("/api/sre/audit")
def sre_audit():
    return get_service().sre.audit_log


@app.get("/api/state")
def state():
    return runtime.snapshot()


# ---- hyperparameters: the six case-study knobs, visible in the app; edits are operator-gated and audited ----
# field -> (label, type, min, max, editable, why-not-editable)
_HPARAMS = {
    "chunk_size_tokens": ("Chunk size (tokens)", int, 100, 2000, False, "Baked into the index at ingest; changing it requires `ingest --rebuild`."),
    "chunk_overlap_tokens": ("Chunk overlap (tokens)", int, 0, 500, False, "Baked into the index at ingest; changing it requires `ingest --rebuild`."),
    "max_hops": ("Max hops (default)", int, 1, 3, False, "Owned by the SRE agent, which throttles 3 -> 1 under load; set per request via the Query Console."),
    "top_k_edges": ("Top-K edges per seed", int, 1, 100, True, ""),
    "rrf_k": ("RRF smoothing constant k", int, 1, 500, True, ""),
    "synthesis_temperature": ("Synthesis temperature", float, 0.0, 1.0, True, ""),
    "extraction_temperature": ("Extraction temperature", float, 0.0, 1.0, True, ""),
    "cache_cosine_threshold": ("Semantic cache cosine threshold", float, 0.5, 1.0, True, ""),
}
_CONFIG_AUDIT = ROOT / "data" / "config_audit.jsonl"


class ConfigIn(BaseModel):
    changes: dict[str, float]
    reviewer: str = Field(min_length=3, max_length=80)


@app.get("/api/config")
def get_config():
    live_hops = runtime.max_hops
    fields = []
    for k, (label, typ, lo, hi, editable, why) in _HPARAMS.items():
        val = live_hops if k == "max_hops" else getattr(settings, k)
        fields.append({"key": k, "label": label, "value": val, "min": lo, "max": hi, "editable": editable, "reason": why,
                       "default": type(settings).model_fields[k].default})
    trail = []
    if _CONFIG_AUDIT.exists():
        trail = [json.loads(x) for x in _CONFIG_AUDIT.read_text().splitlines()[-20:]]
    return {"fields": fields, "thresholds": {k: getattr(settings, k) for k in settings.model_fields if k.startswith(("kpi_", "sre_"))},
            "audit": trail[::-1]}


@app.put("/api/config")
def put_config(body: ConfigIn, who: str = Depends(require_operator)):
    svc = get_service()
    applied = {}
    for k, v in body.changes.items():
        spec = _HPARAMS.get(k)
        if spec is None:
            raise HTTPException(400, f"unknown hyperparameter {k!r}")
        _label, typ, lo, hi, editable, why = spec
        if not editable:
            raise HTTPException(409, f"{k} is read-only: {why}")
        if not (lo <= v <= hi):
            raise HTTPException(422, f"{k} must be in [{lo}, {hi}]")
        applied[k] = (typ(v), getattr(settings, k))
    if not applied:
        raise HTTPException(400, "no changes")
    for k, (new, _old) in applied.items():
        setattr(settings, k, new)
    if "cache_cosine_threshold" in applied:  # captured at construction, so push it into the live cache
        svc.engine.cache.threshold = applied["cache_cosine_threshold"][0]
    entry = {"ts": time.time(), "reviewer": body.reviewer, "caller": who,
             "changes": {k: {"from": old, "to": new} for k, (new, old) in applied.items()}}
    _CONFIG_AUDIT.parent.mkdir(parents=True, exist_ok=True)
    with _CONFIG_AUDIT.open("a") as f:
        f.write(json.dumps(entry) + "\n")
    return {"status": "applied", "entry": entry}


dist = ROOT / "ui" / "dist"
if dist.exists():
    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = dist / path
        return FileResponse(f if path and f.is_file() else dist / "index.html")
