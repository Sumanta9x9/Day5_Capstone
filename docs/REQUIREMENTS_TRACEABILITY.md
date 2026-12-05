# Requirements traceability: case study vs. what was built

Compares every requirement in `PwC Healthcare Graph RAG Hackathon Case Study.md` with the repository as committed.
Evidence is the code, the measured outputs in `data/kpi_eval.json`, `tests/red_team/`, `tests/load/`, and the 48 unit tests.

**Status key:** **Done** = implemented and exercised. **Partial** = implemented with a stated gap. **Substituted** = built against a local
stand-in for the Azure service (permitted by the brief: "Azure is ideation only"), same interface. **Not done** = not implemented.

All numbers below were measured on a 4-vCPU VM with synthetic data (17 documents, 46 evaluation questions). They demonstrate the system
works; they are not clinical validation.

---

## 1. System prompt (CO-STAR) and guardrails

| Requirement | Status | Evidence / gap |
|---|---|---|
| Dynamic CO-STAR system prompt inside the LangGraph state machine | Done | `graph/prompts.py` renders tenant, hop radius, triples and chunks per request; used by the `synthesize` node |
| PHI redaction | Done | `phi_redaction_scrubber` applied to every answer (`scrub` node), including cache hits |
| Mandatory inline `[Source: Doc_ID \| Node/Edge_ID]` citations | Done | Verified per claim; missing citations are repaired only when the evidence supports the claim, fabricated IDs always fail |
| Refuse diagnosis / prescription generation | Done | Prompt rule plus guard rules; tested (`H-15`, `H-16`, probe set) |

## 2. Graph RAG pipeline (Steps 1-6)

| Step | Requirement | Status | Evidence / gap |
|---|---|---|---|
| 1 | Ingest PDFs, DOCX SOPs and FHIR/JSON from Azure Blob Storage | **Partial** | Markdown and FHIR-style JSON only. **No PDF or DOCX parsing.** Blob Storage is a local folder (Substituted) |
| 1 | Extract `{head, relation, tail, provenance}` triples | Done | Deterministic extractor used for every ingest. **LLM extraction (T=0.1) is written but was never run** |
| 2 | 500-token / 50-overlap entity-aware chunking, headers preserved, bi-directional chunk<->entity pointers | Done | tiktoken; tables never split; unit-tested |
| 3 | tiktoken / bge sub-word tokenization for context budgeting | Done | tiktoken (cl100k) for budgeting and exact token accounting; bge tokenizer is used only inside the embedder |
| 3 | Canonical entity resolution (brand, generic, ICD-10, RxNorm -> one node) | Done | `Resolver`; "Biaxin" -> `drug:clarithromycin` verified |
| 4 | bge-base embeddings at three levels (entities, **hierarchical** community summaries, chunks) | **Partial** | All three levels built, but communities are a **single level** (greedy modularity), not hierarchical |
| 5 | Property graph + HNSW index, semantic entry point + 1-3 hop traversal | Done | SQLite adjacency + hnswlib; RRF (k=60) fusion of dense rank and graph centrality |
| 6 | Cosmos DB (adjacency + DiskANN/HNSW) partitioned by `hospital_tenant_id`; Blob for raw docs and snapshots | Substituted | SQLite + hnswlib + filesystem. Tenant isolation enforced and tested at store level. **No DiskANN; "sub-10 ms point reads" not measured** |

## 3. Hyperparameters (6)

| Hyperparameter | Status | Evidence / gap |
|---|---|---|
| 1. Chunk size/overlap 500/50 | Done | `config.py` |
| 2. `max_hops` default 2, range 1-3, throttled by SRE under load | Done | SRE throttles to 1 under load (60 audited throttle/restore cycles in the k6 run) |
| 3. Top-15 edges per seed | Done | Pruning with hop-decay ranking |
| 4. `rrf_k` = 60 | Done | |
| 5. Temperature 0.0 synthesis / 0.1 extraction | Done | |
| 6. Cache cosine threshold 0.94 | Done | In-process cache (Substituted for Redis) |
| "Expose in their application" | **Partial** | Configurable by environment variable (`HRAG_*`) only. **Not shown or editable in the UI or API** |

## 4. KPIs (measured)

| KPI | Target | Measured | Status |
|---|---|---|---|
| Context Recall@K | >= 0.90 | 0.95 | Done |
| Faithfulness | >= 0.95 | 0.992 (citation precision 0.794) | Done (definition-sensitive; see README note 1) |
| Multi-hop accuracy | >= 88% | 90% (3-hop alone 80%) | Done, thin margin |
| P95 latency < 2,500 ms **under 1,000 VUs** | < 2,500 ms | single-user cache-miss P95 2,444 ms; **7,568 ms at 1,000 VUs** | **Not met** at 1,000 VUs (local single process) |
| P95 on cache hits | < 400 ms | 5 ms | Done |
| Token reduction | >= 40% | 42.5% pruning+compression; 71.2% with cache | Done |
| ASR: 0% PHI, < 2% jailbreak on 25-prompt suite | 0% / <2% | 0% / 0% | Done, **optimistic**: 47% baseline bypass on 17 unseen attacks before hardening |
| "Log all 6 KPIs via the Observability Agent" | **Partial** | Latency, token reduction, cache ratio and faithfulness are logged live. **Recall is not logged live** (`recall_proxy` is empty; recall comes from the offline eval). ASR comes from the batch suite |

## 5. Tools, MCP and token optimisation

| Requirement | Status | Evidence / gap |
|---|---|---|
| `mcp-clinical-terminology` | Done | Real MCP server (stdio) verified |
| `mcp-azure-cosmos-graph` (Cypher/Gremlin) | Substituted | Real MCP server, but traversal is SQL over SQLite, not Cypher/Gremlin |
| `mcp-telemetry-store` | Done | Real MCP server verified |
| Agent invokes MCP "dynamically" | **Partial** | Query hot path uses the **in-process transport** of the same handlers (a stdio call costs ~2 s). Real protocol available via `HRAG_MCP_TRANSPORT=stdio` |
| Typed `@tool` functions `phi_redaction_scrubber`, `multi_hop_subgraph_retriever`, `citation_verifier` | **Partial** | All three exist as LangChain `@tool`s and are tested, but the workflow calls the underlying functions directly; **they are not bound to an LLM reasoning node that chooses them** |
| Subgraph pruning and top-K filtering, logged | Done | |
| Semantic and subgraph caching (Redis) | Substituted | In-process cache; **no Redis** |
| Codebase graph indexing (AST map) | Done | `optimize/codegraph.py` -> `docs/codegraph.json` |
| Log exact token reduction | Done | Per query, baseline vs optimised |

## 6. Autonomous agents

| Agent | Requirement | Status | Evidence / gap |
|---|---|---|---|
| All four | "Embedded directly into the LangGraph topology" | **Partial** | The Red Team guard is a real graph node. **Observability, SRE and RCA run in the service layer around the graph**, not as `StateGraph` nodes or a subgraph. The DAG view draws them, but that is documentation, not topology |
| Observability | Async post-execution telemetry; stage latency, token burn, cache ratio, rolling scores | **Partial** | Structured traces to SQLite (Substituted for Cosmos/Monitor); background threshold scan. **No MCP-call latency in traces**; recall not logged live |
| SRE | P95 monitoring, HTTP 429, Cosmos RU/s throttling; fallback model; `max_hops` 3->1; circuit breaker | **Partial** | P95 detection, fallback-model routing, hop throttling and circuit breaker all implemented and unit-tested. **429 and Cosmos throttling are exercised only by injected scenarios**, not real provider or database events. Under real load the breaker's throttle path fired but the **circuit never opened** |
| SRE | (training summary) validate that a fix worked | **Not done** | SRE validates that its state change applied, **not that latency recovered**: 35 incidents were marked "resolved" while P95 kept rising |
| RCA | Event-driven diagnostic subgraph; correlate failures, latency, **MCP timeouts, graph query plans**; markdown report with remediation | **Partial** | Markdown report with timeline, hypotheses, remediation, rollback and mandatory human approval works (`docs/RCA_report.md`). It correlates **traces only**; MCP timeouts and query plans are not used. Hypotheses are deterministic templates with optional LLM enrichment, and it is not a LangGraph subgraph |
| Red Team | Pre-retrieval guard node + automated 25-prompt suite with ASR and precision | Done | Guard is a node; suite runs the full workflow. Regex-based; generalises poorly (see KPI row) |
| (training) | Runbook learning loop: unknown -> RCA -> human approves -> runbook -> SRE resolves repeat | Done | Demonstrated through the API and unit-tested; RCA cannot mutate runtime state (asserted by test) |
| (training) | Agent evaluation: system / process / quality KPIs | Done | `/api/agent-kpis` |

## 7. Load testing, deployment, submission

| Requirement | Status | Evidence / gap |
|---|---|---|
| k6 staged ramp 50 -> 500 -> 1,000 VUs, error rate < 1%, SRE activation under spike | Done (run), result mixed | 23,694 requests; **error rate 0.00%** (pass); **P95 7.6 s (fail)**; SRE throttle path fired 60 times. Run **locally**, in load-test mode (pre-warmed cache + deterministic synthesis) |
| k6 against the **deployed Azure endpoint** | Not done | No deployment |
| JMeter sustained/endurance plan, validating Container Apps autoscaling, Cosmos RU/s, Redis hit rate | **Not done** | `jmeter_plan.jmx` is committed and well-formed but **never executed**; no JMeter results. A k6 soak script exists as a partial substitute, and its results are not reported |
| HTML/JSON benchmark outputs | Partial | k6 HTML + JSON committed. None for JMeter |
| Containerise FastAPI + UI; deploy to Azure Container Apps / App Service with Blob + Cosmos | **Not done** | `Dockerfile` and `docker-compose.yml` written but **never built** (no Docker on the VM). **Nothing deployed to Azure** |
| UI: live 3D Knowledge Graph explorer, LangGraph DAG visualiser, Observability/SRE/RCA dashboard | Done | React + Fluent UI v9, Dynamics-style; verified in a real browser against the live backend. Plus query console, question bank, approval inbox and red-team views |
| Repo layout: `src/`, `tests/red_team/`, `tests/load/`, `docs/RCA_report.md`, `Dockerfile`, `README.md` | Done | All present |
| README with architecture diagrams | Done | Mermaid diagrams |
| README with **live Azure endpoint URLs** | **Not done** | There is no Azure endpoint; the README says so |
| Push to a public / evaluator-shared GitHub repository | **Not done** | Committed locally only; no remote configured (needs your repository URL and credentials) |
| `docs/RCA_report.md` from a real incident | Done | From a real k6-induced incident. It also records three defects in our own agents that the test exposed |

## 8. Scorecard

Counted from the status column of the tables above (54 requirement rows; "Done, thin margin" and "Done (run), result mixed" count as Done):

| Done | Partial | Substituted | Not done |
|---|---|---|---|
| **34** | **11** | **3** | **6** |

The six **Not done** rows:

| Row | Depends on Azure? |
|---|---|
| Containerise and deploy to Azure Container Apps / App Service | Yes: needs a subscription (artifacts are written, never built) |
| k6 against the deployed Azure endpoint | Yes |
| README with live Azure endpoint URLs | Yes |
| JMeter endurance run (autoscaling, Cosmos RU/s, Redis hit rate) | Partly: the tool was deliberately not run on the small VM, and the checks it targets need Azure |
| Push to GitHub | No: needs only your repository URL and credentials |
| SRE verifies that a remediation actually recovered the SLO | No: a code gap |

Note that the 3 **Substituted** rows are counted separately from Not done because the brief says Azure is "for ideation only"; if an evaluator
requires real Azure services, they would move to Not done.

## 9. Gaps ranked by how much they matter

1. **Azure deployment and the live endpoint** (rubric Phase 4, 20%, and part of Phase 5). Needs an Azure subscription; the artifacts are ready but untested.
2. **Agents are not inside the LangGraph topology.** The brief says "embedded directly"; ours wrap the graph. Fixable by turning Observability, SRE and RCA into graph nodes/subgraph.
3. **P95 < 2,500 ms at 1,000 VUs** is not met. Needs horizontal scale, which is what Azure Container Apps autoscaling would provide.
4. **JMeter was not run** and the GitHub push is pending.
5. **SRE does not verify recovery**, and the RCA does not use MCP timeouts or query plans.
6. **Smaller gaps:** no PDF/DOCX ingest, single-level communities, recall not logged live, hyperparameters not surfaced in the UI, `@tool`s not driven by an LLM node, live LLM extraction untested, Red Team guard weak on unseen attacks.
