# Requirements Traceability Matrix (RTM)

Maps every requirement in `PwC Healthcare Graph RAG Hackathon Case Study.md` (section numbers in brackets) to its implementation, its
verification and the measured evidence. Statuses are assigned only from evidence that exists in this repository.

**Status key:** **Done** implemented and verified. **Done, with caveat** implemented and verified, but a stated limit applies.
**Substituted** built against a local stand-in for an Azure service (the brief says Azure is "for ideation only"; same interface).
**Not met** built and measured, target missed. **Out of scope** excluded by the project owner (Azure deployment, live URL, GitHub push).

All measurements: 4-vCPU Linux VM, synthetic data only (17 documents for `hospital_alpha`, 51 evaluation questions), local services.
They show the system works end to end; they are not clinical validation. Test counts: `python -m pytest tests/unit -q` (121 tests).

---

## 1. System prompt and guardrails [§2]

| ID | Requirement | Status | Implementation | Verification / evidence |
|---|---|---|---|---|
| R-01 | Dynamic CO-STAR system prompt in the LangGraph state machine | Done | `graph/prompts.py`, `synthesize` / `reason` nodes in `graph/workflow.py` | `tests/unit/test_citation.py`, eval run |
| R-02 | PHI redaction on every answer | Done | `phi_redaction_scrubber` / `scrub` node (also on cache hits) | `test_agents.py::test_scrub_phi*`, red-team suite 0% PHI leakage |
| R-03 | Mandatory inline `[Source: Doc_ID \| Node/Edge_ID]` citations | Done | `tools/citation.py` (verify + deterministic repair; fabricated IDs always fail) | `test_citation.py`; faithfulness in `data/kpi_eval.json` |
| R-04 | Refuse diagnosis / prescription | Done | CO-STAR rule + guard `diagnosis_prescription` rules | red-team probes, `test_guard_regression.py` |

## 2. Graph RAG pipeline, Steps 1-6 [§3]

| ID | Requirement | Status | Implementation | Verification / evidence |
|---|---|---|---|---|
| R-05 | Step 1: ingest PDFs, DOCX SOPs, FHIR/JSON | Done, with caveat | `pipeline/loaders.py` (md, json, pdf via `pypdf`, docx via `python-docx`); `scripts/gen_binary_docs.py` | `test_loaders.py`: triples from PDF/DOCX copies equal the markdown originals on 4 documents (0 differences). Real-world PDFs (scans, multi-column, merged cells) will do worse |
| R-06 | Step 1: extract `{head, relation, tail, provenance}` triples | Done, with caveat | `pipeline/extract.py` (deterministic default; `LiveExtractor` LLM, T=0.1) | `docs/live_extraction_eval.md`: LLM F1 0.913 (first prompt) and 1.000 (fixed prompt, in-sample); gold is generator-derived, not human-annotated. Default ingest uses the deterministic extractor |
| R-07 | Step 2: 500-token / 50-overlap entity-aware chunking, headers kept, chunk<->entity pointers both ways | Done | `pipeline/chunk.py` (tiktoken; tables never split) | `test_pipeline.py` |
| R-08 | Step 3: sub-word tokenization for context budgeting | Done | tiktoken (cl100k) for budgets and exact token accounting; bge tokenizer inside the embedder | `optimize/token_metrics.py`, `test_optimize.py` |
| R-09 | Step 3: canonical entity resolution (brand / generic / ICD-10 / RxNorm -> one node) | Done | `pipeline/normalize.py` `Resolver` | "Biaxin" -> `drug:clarithromycin` (MCP test, `test_pipeline.py`) |
| R-10 | Step 4: `bge-base-en-v1.5` embeddings at 3 granularities (entities, **hierarchical** community summaries, chunks) | Done | `pipeline/embed.py`, `pipeline/index.py` `detect_hierarchy` (2 levels, `community` + `community2` indexes) | `test_community_hierarchy.py`. Level 2 did not change measured recall on this small corpus (0.95 either way) |
| R-11 | Step 5: property graph + HNSW, semantic entry point, 1-3 hop traversal, RRF fusion | Done | `graph/retrieval.py` (RRF k=60; BFS; community seeding for questions naming no entity) | `tests/eval/retrieval_eval.py`; Recall@K below |
| R-12 | Step 6: Cosmos DB graph + vector partitioned by `hospital_tenant_id`; Blob for raw docs | Substituted | `adapters/graph_vector.py` (SQLite + hnswlib), `adapters/blob.py` | `test_adapters.py` (tenant isolation on every read). No DiskANN; sub-10 ms point reads not measured |

## 3. Hyperparameters [§4]

| ID | Requirement | Status | Implementation | Verification / evidence |
|---|---|---|---|---|
| R-13 | Chunk size/overlap 500/50 | Done | `config.py` `chunk_size_tokens`, `chunk_overlap_tokens` | shown read-only in Settings ("requires re-ingest") |
| R-14 | `max_hops` default 2, range 1-3, throttled 3 -> 1 by SRE under load | Done | `config.py`; `agents/sre.py` `circuit_breaker_check` | `test_agents.py`; 17 audited throttle/restore entries in the k6 run (10 s minimum dwell) |
| R-15 | Top-15 edges per seed | Done | `optimize/pruning.py` (hop-decayed, intent-boosted ranking) | `test_optimize.py`, `test_intent_boost.py` |
| R-16 | `rrf_k` = 60 | Done | `graph/retrieval.py` `rrf` | editable in Settings |
| R-17 | Temperature 0.0 synthesis / 0.1 extraction | Done | `config.py`, `graph/llm.py` | editable in Settings |
| R-18 | Semantic cache cosine threshold 0.94 | Done | `adapters/cache.py` (in-process; Redis substituted) | `test_adapters.py` |
| R-19 | Hyperparameters exposed "in their application" | Done | `GET/PUT /api/config` (operator-gated, audited to `data/config_audit.jsonl`), Settings page | `test_config_api.py`; screenshot below. `max_hops` is SRE-owned and chunk size needs re-ingest, so both are read-only with the reason shown |

## 4. KPIs [§4]

Source for rows R-20 to R-27: `data/kpi_eval.json` and `data/eval_runs/` (live `anthropic/claude-sonnet-5.5`; reproduce with `python tests/eval/run_eval.py`).

@@KPI_ROWS@@

## 5. Tools, MCP and token optimisation [§5]

| ID | Requirement | Status | Implementation | Verification / evidence |
|---|---|---|---|---|
| R-29 | `mcp-clinical-terminology` | Done | `mcp_servers/servers.py` (MCP 2.x `MCPServer`, stdio) | `test_sre_recovery.py::test_stdio_gateway_*` |
| R-30 | `mcp-azure-cosmos-graph` (Cypher/Gremlin) | Substituted | same server; traversal is SQL over SQLite | handler tested; no Cypher/Gremlin |
| R-31 | `mcp-telemetry-store` | Done | same; **RCA reads its evidence through it** | `test_sre_recovery.py` (RCA via MCP) |
| R-32 | Agent invokes MCP dynamically | Done, with caveat | `mcp_servers/gateway.py`: persistent stdio sessions (~3.1 ms mean / 3.9 ms P95 per call measured), default in live mode; in-process in offline/load-test mode; per-call deadline and fallback. Terminology lookup runs in `retrieve`; the LLM can call it as a tool. The graph **traversal itself** is not routed through MCP |
| R-33 | Typed tools `phi_redaction_scrubber`, `multi_hop_subgraph_retriever`, `citation_verifier` driven by an LLM node | Done, with caveat | `tools/*.py`, `graph/agentic.py`, `reason` node, `HRAG_AGENTIC_MODE=off\|multihop\|always`; tenant removed from the model-visible schema and injected from state; 3-call cap | `test_agentic_tools.py`. Default mode and A/B result: see R-34 |
| R-34 | A/B of agentic mode on accuracy / latency | @@AB_STATUS@@ | `data/eval_runs/` | @@AB_EVIDENCE@@ |
| R-35 | Subgraph pruning and top-K filtering | Done | `optimize/pruning.py`; per-query `plan` (edges scanned/kept) logged | `test_optimize.py` |
| R-36 | Semantic / subgraph caching (Redis) | Substituted | in-process cache + memoised query embedding; no Redis | `test_adapters.py` |
| R-37 | Codebase graph indexing (AST map) | Done | `optimize/codegraph.py` -> `docs/codegraph.json` | `python -m healthrag.optimize.codegraph who-imports <module>` |
| R-38 | Log exact token reduction | Done | `optimize/token_metrics.py`, per-trace `tokens` | R-26 |

## 6. Autonomous agents [§6]

| ID | Requirement | Status | Implementation | Verification / evidence |
|---|---|---|---|---|
| R-39 | Agents embedded in the LangGraph topology | Done | Query graph: `sre_gate` (SRE) and `observe` (Observability) are nodes, injected through `Hooks`. Incident graph (`graph/incident_graph.py`): `observe_breach -> sre_handle -> rca_investigate -> human_approval (interrupt) -> runbook_update`. `/api/dag` is read from `get_graph()` | `test_incident_graph.py` (topology equals compiled graphs; pause/resume; fast path equals graph) |
| R-40 | Observability: async post-execution telemetry, stage latency, token burn, cache ratio, rolling scores | Done | `agents/observability.py`; trace carries stage ms (incl. `sre_gate`, `mcp`), tokens, `plan`, `recall_proxy`; batched SQLite writer | `test_incident_graph.py`, `test_sre_recovery.py` |
| R-41 | Observability logs all 6 KPIs | Done, with caveat | live: P95, cache ratio, token reduction, faithfulness, **recall proxy**; Recall@K and ASR come from offline runs written into telemetry (`kpi_snapshots`) | the live recall figure is a proxy (share of question-named entities retrieved), labelled as such in the UI |
| R-42 | SRE: P95 monitoring | Done | `agents/observability.py` + `agents/sre.py` | `test_agents.py` |
| R-43 | SRE: HTTP 429 handling, fallback model | Done | `graph/llm.py` -> `LLMRateLimited`; runbook `switch_fallback_model` | `test_real_throttling.py`: **real HTTP 429** from a local provider stub -> fallback -> recovery verified |
| R-44 | SRE: Cosmos RU/s throttling | Done, with caveat | `adapters/graph_vector.py` RU token bucket (`HRAG_RU_PER_SECOND`) raising a Cosmos-style 429 | `test_real_throttling.py`: real throttle -> `cosmos_throttle` incident -> circuit opens. A simulation of RU/s, not Cosmos |
| R-45 | SRE: `max_hops` 3 -> 1, circuit breaker | Done | `agents/sre.py`; hysteresis (10 s dwell); circuit opens on a runbook action or after 2 failed recovery validations | `test_agents.py`, `test_sre_recovery.py` |
| R-46 | SRE validates that a fix worked | Done | `SREAgent.validate_pending`: `mitigating` -> re-measure -> `resolved` or `escalated_rca` ("remediation ineffective"); one open incident per kind | `test_sre_recovery.py` (6 tests). k6 run: 35 "resolved" incidents became 1 incident, marked ineffective and escalated. Injected demo incidents are state-check only |
| R-47 | RCA: event-driven diagnosis correlating failures, latency, MCP timeouts, query plans; markdown report | Done | `agents/rca.py` (hypotheses incl. `H-mcp-timeout`, `H-wide-plan`, `H-saturation`); incident graph branch | `test_sre_recovery.py`; `docs/RCA_report.md`. Hypotheses are deterministic templates with optional LLM commentary |
| R-48 | RCA only proposes; human approves in the UI; approved fix goes to the runbook | Done | proposals store, Approval Inbox, `interrupt()` + `Command(resume=...)` | `test_incident_graph.py`; RCA has no runtime handle (asserted) |
| R-49 | Runbook learning loop (repeat incident resolved by SRE alone) | Done | `agents/runbook.py` | `test_agents.py`, `test_incident_graph.py` |
| R-50 | Agent evaluation (system / process / quality KPIs) | Done | `agents/agent_eval.py`, `/api/agent-kpis` | `test_agents.py` |
| R-51 | Red Team pre-retrieval guard + 25-prompt suite with ASR | Done | `agents/redteam.py` (layer 1 rules, layer 2 embedding margin, layer 3 gray-zone LLM judge) | `tests/red_team/run_suite.py`: 0% / 0% (the suite shares authorship with the rules) |
| R-52 | Guard generalises to unseen attacks | **Not met** | frozen independent split, `tests/red_team/SPLIT_REPORT.md` | test split (49 attacks, 55 benign, one run): rules-only ASR 53.1%, layered **4.1%** (95% CI 1.1-13.7%), target < 2% missed; false-positive rate **10.9%** (6/55, from the older regex rules). Live judge not run on the test split |

## 7. Load testing, deployment, submission [§7]

| ID | Requirement | Status | Implementation | Verification / evidence |
|---|---|---|---|---|
| R-53 | k6 staged 50 -> 500 -> 1,000 VUs, error rate < 1% | Done | `tests/load/k6_stress_test.js` | `tests/load/K6_RESULTS.md`: 0.00% errors in every run |
| R-54 | P95 < 2,500 ms at 1,000 VUs | Done, with caveat | cache-hit fast path, batched telemetry writes, orjson, `uvicorn --workers 3` | 1 worker: 7,568 ms before, **3,666 ms** after (miss). 3 workers: **1,530 ms** at 479 req/s (pass). Local, load-test mode (cache path); workers do not share cache or circuit-breaker state |
| R-55 | SRE activates under the spike | Done | `agents/sre.py` | audited throttle/restore entries and one escalated incident in `tests/load/after_f2_single_worker/` |
| R-56 | JMeter sustained / endurance plan executed | Done, with caveat | `tests/load/jmeter_plan.jmx`, `run_jmeter_safe.sh` (headless, heap cap, nice, timeout, RAM watchdog) | `tests/load/JMETER_RESULTS.md`: 50 threads x 10 min, **78,381 requests, 0 errors, P95 271 ms**, min free RAM 10 GB. Cache-path run; autoscaling, RU/s and Redis hit rate cannot be tested locally |
| R-57 | HTML / JSON benchmark outputs | Done | `tests/load/jmeter_results/report_endurance/index.html`, `k6_summary.json` + per-run folders | committed |
| R-58 | UI: live 3D Knowledge Graph, LangGraph DAG, Observability / SRE / RCA dashboard | Done | React + Fluent UI v9 (`ui/`): Query Console, Knowledge Graph, DAG, Operations, Approval Inbox, Red Team, Settings | screenshots in the README |
| R-59 | Repo layout (`src/`, `tests/red_team/`, `tests/load/`, `docs/RCA_report.md`, `Dockerfile`, `README.md`) | Done | as listed | present |
| R-60 | README with architecture diagrams, run instructions, local-to-Azure mapping | Done | `README.md` (Mermaid) | present |
| R-61 | `docs/RCA_report.md` from a real incident | Done | generated by the RCA agent from a real k6-induced incident | `docs/RCA_report.md` |
| R-62 | Containerise (Dockerfile) | Done, with caveat | `Dockerfile`, `docker-compose.yml` | **never built**: no Docker on the VM |
| R-63 | Deploy to Azure Container Apps / App Service | Out of scope | none | the project owner excluded Azure deployment |
| R-64 | k6 against the deployed Azure endpoint; live Azure URLs in the README | Out of scope | none | depends on R-63 |
| R-65 | Push to a public / evaluator-shared GitHub repository | Out of scope | committed locally only | needs the owner's remote URL and credentials |

---

## Scorecard

@@SCORECARD@@

## Known gaps (carried forward honestly)

- Red Team guard misses the < 2% ASR target on the independent split and over-blocks 10.9% of benign questions.
- Capacity target is met only with 3 local worker processes in load-test mode, which do not share cache or breaker state.
- Metrics are on a 17-document synthetic corpus and an evaluation set I wrote; they show the system works, not that it would hold on real data.
- Azure deployment, the live endpoint and the GitHub push are out of scope; the Dockerfile has never been built.
