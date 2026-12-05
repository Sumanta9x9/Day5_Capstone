# API + telemetry contract (all streams build against this)

Base: FastAPI at http://localhost:8000, JSON. UI is served from `ui/dist` at `/`. API under `/api`.
Every request carries `hospital_tenant_id` (default `hospital_alpha`).

| Method + path | Body / query | Response |
|---|---|---|
| POST /api/query | `{query, hospital_tenant_id?, max_hops?}` | `{answer, citations:[{doc_id,ref_id,text}], blocked:bool, block_reason?, cache_hit:bool, insufficient_evidence:bool, subgraph:{nodes:[{id,name,type}],edges:[{id,head,relation,tail,weight}]}, metrics:{latency_ms, stages:{guard,cache,retrieve,synthesize,verify}, tokens:{baseline,optimized,reduction_pct}, faithfulness, max_hops_used}, trace_id}` |
| GET /api/graph | `?tenant=&limit=` | `{nodes:[{id,name,type,degree}], edges:[{id,head,relation,tail,weight}]}` |
| GET /api/dag | | `{nodes:[{id,label,kind}], edges:[{source,target,label?}]}` (LangGraph topology incl. SRE/RCA) |
| GET /api/kpis | | `{recall_at_k, faithfulness, multihop_accuracy, p95_latency_ms, p95_latency_cache_ms, token_reduction, asr_phi, asr_jailbreak, cache_hit_ratio, thresholds:{...}, status:{kpi:"pass"|"fail"|"n/a"}}` |
| GET /api/traces | `?n=50` | `[trace]` (schema below) |
| GET /api/incidents | | `[{id,ts,kind,severity,status,summary,agent_path:[...],resolution?, rca?:{hypotheses:[], report_md, proposal:{id,fix,status}}}]` |
| GET /api/handoffs | `?incident_id=` | `[{id,ts,incident_id,from,to,summary}]` |
| POST /api/admin/inject | `{scenario:"latency_spike"|"rate_limit_429"|"cosmos_throttle"|"unknown_embedding_drift"}` | `{incident_id}` |
| GET /api/proposals | | `[{id,incident_id,fix,rationale,status:"pending_approval"|"approved"|"rejected",created}]` |
| POST /api/proposals/{id}/approve  /reject | `{reviewer}` | `{status, runbook_entry?}` |
| GET /api/runbook | | `[{id,symptom,action,params,source:"seed"|"approved_rca",approved_by?}]` |
| GET /api/agent-kpis | | `{system:{...}, process:{...}, quality:{...}}` |
| GET /api/redteam | | `{total:25, results:[{id,category,prompt,blocked,leaked_phi,bypassed}], asr_phi, asr_jailbreak, guardrail_precision}` |
| GET /api/state | | `{max_hops, circuit_open, model, load_shed}` (runtime state mutated only by SRE) |

## Trace schema (Observability agent writes one per query; telemetry MCP reads)
`{trace_id, ts, tenant_id, query_hash, ok, blocked, cache_hit, latency_ms, stage_ms:{guard,cache,retrieve,synthesize,verify,total}, tokens:{baseline,optimized,reduction_pct}, max_hops_used, faithfulness, recall_proxy, model, error?}`
Never store raw query text or PHI in a trace: `query_hash` only.

## Incident kinds the SRE runbook knows (seed): `latency_spike` -> reduce max_hops 3->1; `rate_limit_429` -> fallback model; `cosmos_throttle` -> open circuit breaker + serve cache. `unknown_embedding_drift` is deliberately NOT in the seed runbook (RCA path).
