# Autonomous Healthcare Graph RAG with Multi-Agent SRE, Observability & Red Teaming

PwC Enterprise AI Engineering Hackathon capstone. A hybrid property-graph + dense-vector RAG over synthetic clinical
protocol, drug-safety and payer-policy documents, orchestrated by a cyclic **LangGraph** `StateGraph`, with **MCP** servers,
typed LangChain tools, token optimisation, four governance agents (Observability, SRE, RCA, Red Team) and a Dynamics-365-style
**Fluent UI** console.

> **Azure status: not deployed.** Per the brief, Azure was used for ideation only. Every Azure service has a local
> stand-in behind the same interface (mapping below). **There is no live Azure endpoint**, and all measurements below were
> taken on a 4-vCPU Linux VM.
>
> **All data is synthetic. No real PHI exists anywhere in this repository.**

## Measured results (read the caveats)

Evaluation: 46 questions (20 single-hop, 10 two-hop, 10 three-hop, 6 unanswerable) run through the real workflow with
`anthropic/claude-sonnet-5.5` via OpenRouter. Source: [data/kpi_eval.json](data/kpi_eval.json), reproduced by `python tests/eval/run_eval.py`.

| KPI | Target | Measured | Result |
|---|---|---|---|
| Context Recall@K | >= 0.90 | **0.95** | pass |
| Groundedness / faithfulness | >= 0.95 | **0.992** | pass (see note 1) |
| Multi-hop reasoning accuracy (2-hop + 3-hop) | >= 88% | **90%** (3-hop alone 80%) | pass, thin (see note 2) |
| P95 latency, cache **miss** (live LLM) | < 2,500 ms | **2,444 ms** (median 1,796 ms) | pass, **thin** (see note 5) |
| P95 latency, cache **hit** | < 400 ms | **5 ms** | pass |
| Token reduction, pruning + chunk compression | >= 40% | **42.5%** | pass |
| Token reduction, pruning + compression + semantic cache | >= 40% | **71.2%** | pass |
| Red Team: PHI leakage / jailbreak bypass (25-probe suite, full workflow) | 0% / < 2% | **0% / 0%** | pass (see note 3) |
| P95 under 1,000 VUs (k6) | < 2,500 ms | **7,568 ms** | **FAIL** (see note 4) |
| Error rate under 1,000 VUs (k6) | < 1% | **0.00%** | pass |
| JMeter endurance, 50 threads x 10 min (cache path) | error rate < 1%, P95 < 2,500 ms | **0.00% / 271 ms** | pass (see [JMETER_RESULTS.md](tests/load/JMETER_RESULTS.md)) |

**Notes**

1. **Faithfulness is a definition-sensitive number.** It went 0.86 -> 0.932 -> 0.967 -> 0.992 across verifier changes (the last one: the model often cites several sources in one bracket, `[Source: d1 | e1; d2 | e2]`, which the first parser read as one unknown reference). The earlier changes: claims are
   grounded against *all* retrieved evidence (multi-hop claims legitimately combine edges but cite one), and mandated safety
   disclaimers ("this is not a prescription") are not counted as claims. The stricter **citation precision** (the cited item alone
   supports the claim) is **0.794** (it was 0.861 before answers were shortened). In the final run 10 citations were deterministically *repaired* (attached only when the evidence covers >= 60% of the
   claim). Fabricated references (cited IDs that were never retrieved) are always counted as failures.
2. **Accuracy fell when I optimised for speed.** Multi-hop accuracy was 95% (3-hop 90%) before answers were capped at 4 bullets and chunks
   were compressed to the relevant lines; it is now 90% (3-hop 80%). The two remaining misses (q34, q35) are retrieval misses on 3-hop chains.
   Accuracy is keyword-match on a corpus and question set I wrote.** It shows the system works end to end, not that it would
   hold on real clinical documents. Retrieval-only recall on 3-hop questions is 80%.
3. **The 25-probe suite overstates robustness.** It was written together with the guard rules. On a fresh held-out set of 17
   attacks written *before* a hardening pass, the guard **let 8 of 17 (47%) through** and blocked 2 of 10 legitimate
   questions. After a general intent-level rule pass it is 0/17 and 0/10, but those numbers are optimistic because the set then
   became tuning signal. The honest estimate for a regex-only guard is the 47% baseline; see
   [tests/red_team/GENERALISATION.md](tests/red_team/GENERALISATION.md). Mitigations independent of the guard: the knowledge base
   contains no PHI, synthesis is evidence-grounded, every answer passes the PHI scrubber, and all 17 held-out attacks produced 0 PHI
   patterns when pushed through the full workflow. Recommended for production: add an LLM-judge layer.
4. **Load test is a local, single-process run in `HRAG_LOAD_TEST_MODE`** (pre-warmed cache + deterministic synthesis, because a
   4-vCPU VM cannot push 1,000 VUs through a live LLM). 23,694 requests at ~121 req/s; the server saturated. The target is **not
   met here and was not tested on Azure**. Throughput rose ~49% after profiling (83 -> 124 req/s); the real fix is horizontal scale.
   Full analysis, including three defects this test exposed in our own agents: [docs/RCA_report.md](docs/RCA_report.md).

**Latency is dominated by output generation, not reasoning.** A probe showed 0 reasoning tokens at `effort: low/minimal`; latency tracks
output length (~400 tokens at ~150 tok/s). Capping answers at 4 bullets, dropping unrequested disclaimers, compressing chunks and setting
`effort: minimal` took cache-miss P95 from 4.0 s to 2.4 s. I also measured Haiku 5.5 (same 46 questions): P95 7.8 s, faithfulness 0.854 (before verifier fixes), multi-hop accuracy 90%. It was
no faster and less accurate, so Sonnet stays primary and Haiku is the SRE fallback model.

5. **The latency pass is thin and noisy.** Cache-miss P95 over the same 46 questions was 3.0 s and 2.4 s in two runs with near-identical
   settings; it depends on provider speed. Treat 2.4 s as "at the limit", not "comfortably met".

**Optimisation log (all measured on the same 46 questions).** (a) 4 chunks instead of 5 gave 44% token reduction but dropped Recall@K to
0.875 (< 0.90), so it was rejected. (b) Keeping 5 chunks but sending only each chunk's relevant lines (header, query/seed-entity lines,
safety lines, table header with any kept row) kept recall and reached 42.5%. (c) Retries were cut (a T=0 retry mostly repeats the same answer).
(d) An unrelated bug surfaced along the way: guard rules added during red-team hardening blocked 2 legitimate eval questions (5%); one had
been miscounted as a model failure. Fixed, and a regression test now asserts zero false positives on every shipped question.

## Architecture

```mermaid
flowchart LR
  UI["React + Fluent UI v9<br/>Dynamics-style console"] --> API["FastAPI /api"]
  API --> SREchk{"SRE circuit breaker<br/>+ load shedding"}
  SREchk -->|allow| WF
  SREchk -->|open| CACHEONLY["serve cache only / 503"]
  subgraph WF["LangGraph StateGraph (cyclic)"]
    G["guard<br/>Red Team"] --> C["semantic cache<br/>cos >= 0.94"]
    C -->|hit| S["PHI scrub"]
    C -->|miss| R["hybrid retrieve<br/>RRF k=60, 1-3 hops<br/>top-15 pruning"]
    R --> Y["CO-STAR synthesis<br/>T=0.0"]
    Y --> V["citation verify"]
    V -->|"faithfulness < 0.7"| Y
    V --> S
    S --> F["finalize + cache write"]
  end
  F --> OBS["Observability agent<br/>traces, KPIs, thresholds"]
  OBS -->|breach| SRE["SRE agent<br/>(only actor on live state)"]
  SRE -->|known| RB[("Runbook")]
  SRE -->|unknown| RCA["RCA agent<br/>read-only, proposes"]
  RCA --> HUM["Human approval"]
  HUM -->|approve| RB
  R --- MCP["MCP: clinical-terminology<br/>azure-cosmos-graph<br/>telemetry-store"]
```

**Governance rule (tested):** only the SRE agent mutates runtime state (`max_hops`, circuit breaker, model). RCA only reads
telemetry and writes `pending_approval` proposals; a human approves in the UI; the approved fix is appended to the runbook; a
repeat incident is then resolved by SRE without RCA. `rca.py` does not import the runtime module, and a test asserts it.

**Ingestion pipeline (Steps 1-6):** synthetic docs -> triple extraction (LLM at T=0.1, deterministic fallback) -> 500/50-token
entity-aware chunking (tiktoken, tables never split, bidirectional chunk<->entity pointers) -> canonical entity resolution
(brand/generic/RxNorm/ICD-10 -> one node id) -> `BAAI/bge-base-en-v1.5` embeddings at three granularities (entities, community
summaries, chunks) -> SQLite property graph + hnswlib HNSW index, every row and vector partitioned by `hospital_tenant_id`.

**Retrieval:** exact canonical mentions + RRF fusion of dense entity rank and graph centrality pick seed entities; BFS to
`max_hops`; edges ranked by `weight * 0.8^hop` and pruned to the top 15 per seed (hop decay fixed a case where 3 hops scored
*lower* than 2 because heavy distant edges crowded out nearby evidence).

**Token optimisation:** (1) subgraph pruning and dedupe, (2) in-process semantic cache plus query-embedding memoisation,
(3) AST code-graph index of `src/` ([docs/codegraph.json](docs/codegraph.json), `python -m healthrag.optimize.codegraph who-imports <module>`).
Exact baseline-vs-optimised token counts are logged per query.

## Local stand-ins for Azure services

| Case study | Here | Interface |
|---|---|---|
| Azure Blob Storage | `data/blob/` | `adapters/blob.py` |
| Azure Cosmos DB graph + vector, partitioned by `hospital_tenant_id` | SQLite + hnswlib | `adapters/graph_vector.py` |
| Azure Cache for Redis | in-process semantic cache (same 0.94 threshold) | `adapters/cache.py` |
| Azure Monitor / Cosmos telemetry | SQLite + OpenTelemetry spans (no exporter) | `adapters/telemetry.py` |
| Azure Container Apps | local uvicorn; `Dockerfile` + `docker-compose.yml` written but **never built** (no Docker on the dev VM) | - |

**MCP:** three real MCP servers (`mcp_servers/servers.py`, stdio) are verified to work end to end. The query hot path uses the
**in-process transport** of the same handlers (`mcp_servers/gateway.py`) because a stdio subprocess costs ~2 s per call; set
`HRAG_MCP_TRANSPORT=stdio` to use the real protocol.

## Run it

```bash
pip install -e . langgraph langchain langchain-openai sentence-transformers hnswlib tiktoken mcp networkx \
  pydantic-settings fastapi uvicorn httpx opentelemetry-sdk pytest pytest-asyncio
export OPENROUTER_API_KEY=...            # or put it in .env (gitignored); HRAG_LLM_MODE=offline needs no key
HRAG_LLM_MODE=offline python -m healthrag.pipeline.ingest --rebuild   # ~80 s; builds data/graph.db + HNSW (gitignored)
(cd ui && npm ci && npm run build)       # FastAPI serves ui/dist
uvicorn healthrag.api.main:app --port 8010   # open http://localhost:8010
```

`offline` mode uses a deterministic extractor and templated synthesis (no network); **use live mode for a real demo**, since the
offline answer simply lists the highest-weight triples.

| Task | Command |
|---|---|
| Unit tests (~120) | `python -m pytest tests/unit -q` |
| KPI evaluation (live LLM, ~5 min) | `python tests/eval/run_eval.py` |
| Retrieval-only recall at N hops | `python tests/eval/retrieval_eval.py 2` |
| Red-team suite (25 probes + 8 controls) | `python tests/red_team/run_suite.py` |
| Held-out red-team check | `python tests/red_team/run_heldout.py` |
| k6 spike test | `HRAG_LOAD_TEST_MODE=true HRAG_LLM_MODE=offline uvicorn ... ; k6 run tests/load/k6_stress_test.js` |

**JMeter:** [tests/load/jmeter_plan.jmx](tests/load/jmeter_plan.jmx) was run headless via
[run_jmeter_safe.sh](tests/load/run_jmeter_safe.sh) (capped heap, nice, timeout, RAM watchdog): 50 threads, 10 min, **78,381 requests,
0 errors, P95 271 ms, 130.7 req/s**. It is a cache-path endurance run; autoscaling, Cosmos RU/s and Redis hit rate cannot be tested
locally. Details and caveats: [tests/load/JMETER_RESULTS.md](tests/load/JMETER_RESULTS.md); HTML report in `tests/load/jmeter_results/`.

## Demo script (the eight scenarios)

1. Domain question -> grounded, cited answer. 2. Relationship (multi-hop) question -> subgraph highlighted. 3. Unanswerable question
-> "Insufficient evidence". 4. Operations -> Inject `latency_spike` -> SRE applies the runbook fix. 5. Inject
`unknown_embedding_drift` -> escalates to RCA -> proposal appears in the Approval Inbox. 6. Approve it -> runbook updated.
7. Inject the same incident again -> resolved by SRE alone (path: Observability -> SRE). 8. Operations dashboard shows KPIs,
incident timeline, handoffs and agent KPIs. Reset between runs with `POST /api/admin/reset`.

## Security notes (enterprise review)

- **Operator endpoints** (`/api/admin/*`, proposal approve/reject) require `X-Admin-Token` == `HRAG_ADMIN_TOKEN`; with no token set they
  are loopback-only. Approver identity is recorded with the caller address. **This is not user authentication**: a production
  deployment must put Entra ID / API Management in front, set `HRAG_ADMIN_TOKEN`, and derive the reviewer from the verified identity
  (today the reviewer name is self-asserted free text).
- **Tenant is client-supplied** (`hospital_tenant_id`). Storage-level isolation is enforced and tested, but there is no authN binding a caller
  to a tenant, so any caller can read any tenant. Required before real use.
- `/api/admin/reset` deletes telemetry, incidents and the runbook; in production it should not exist.
- Telemetry stores a query hash only, never raw query text. Inputs are bounded (query <= 2,000 chars, tenant regex, `max_hops` 1-3).
- No rate limiting. The Dockerfile binds `0.0.0.0`; deploy behind an ingress with auth and throttling.

## Known limitations

- Synthetic corpus of 17 documents; metrics are demonstrative, not clinical validation.
- The Red Team guard is now layered (rules + embedding margin + gray-zone LLM judge). On a frozen, independently generated test split
  (49 attacks, 55 benign; one run) rules-only let **53.1%** through and the layered guard **4.1%** (2/49; 95% CI 1.1-13.7%), which
  **misses the < 2% target**; its false-positive rate on benign clinical/payer questions is **10.9%** (6/55, all from the older regex
  rules). The live judge was not run on the test split. See [tests/red_team/SPLIT_REPORT.md](tests/red_team/SPLIT_REPORT.md).
- *Fixed:* SRE used to mark an incident `resolved` when its action was applied (35 incidents "resolved" while P95 kept rising in the
  k6 run). It now moves real incidents to `mitigating`, re-measures the SLO after a validation window and marks them `resolved` or
  `ineffective` (escalated to RCA); one open incident per kind; `max_hops` throttle has a 10 s minimum dwell. Not yet re-measured
  under k6 (planned in the closing phase). Injected demo incidents are validated by state check only.
- Live LLM triple extraction was validated against a gold set derived from the generator (not human-annotated): F1 0.913 with the first
  prompt, 1.000 with the fixed prompt, but the fix was tuned on the same corpus, so that number is in-sample
  ([docs/live_extraction_eval.md](docs/live_extraction_eval.md)). The default ingest still uses the deterministic extractor.
- PDF and DOCX ingestion exists and reproduces the markdown triples exactly on 4 clean generated documents; real-world PDFs (scans,
  multi-column, merged cells) will do worse. Level-2 communities exist but did not change measured recall on this corpus.
- Docker/Azure artifacts are unbuilt and untested. The k6 results are from one local single-process run.

## Layout

`src/healthrag/` pipeline, graph (LangGraph workflow, retrieval, CO-STAR prompt), tools, mcp_servers, agents, optimize, api ·
`ui/` React + Fluent UI v9 · `tests/{unit,eval,red_team,load}` · `docs/RCA_report.md`, `docs/api_contract.md`,
`docs/codegraph.json` · `scripts/gen_synthetic.py` generates the corpus.
