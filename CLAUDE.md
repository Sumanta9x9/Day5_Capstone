# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with this repository.

## Status and commands

Built and working end to end (see README.md for measured KPIs and honest caveats). Python 3.14 venv at `~/venv`; the package is
installed editable (`pip install -e .`). Secrets live in `.env` (gitignored): `OPENROUTER_API_KEY`.

```bash
HRAG_LLM_MODE=offline python -m healthrag.pipeline.ingest --rebuild   # builds data/graph.db + data/index (gitignored, ~80 s)
uvicorn healthrag.api.main:app --port 8010                            # serves API + ui/dist. NOT 8000: it is used by an unrelated process
(cd ui && npm run build)                                              # Vite -> ui/dist
python -m pytest tests/unit -q                                        # ~120 tests (~60 s); one test: pytest tests/unit/test_citation.py::test_name
python tests/eval/run_eval.py [--model M] [--sample N] [--out F]      # live KPI eval, writes data/kpi_eval.json (~5 min, spends credits)
python tests/red_team/run_suite.py ; python tests/red_team/run_heldout.py
~/tools/k6 run tests/load/k6_stress_test.js                           # k6 binary lives outside the repo; start the server with HRAG_LOAD_TEST_MODE=true HRAG_LLM_MODE=offline (add `--workers 3` for the capacity result)
tests/load/run_jmeter_safe.sh /tmp/jm -JPORT=8010 -JTHREADS=50 -JDURATION=600   # JMeter 5.6.3 in ~/tools; headless, capped heap, RAM watchdog. Never run the JMeter GUI on this VM
python -m healthrag.optimize.codegraph [who-imports <module>]         # AST dependency map -> docs/codegraph.json
```

Gotchas learned the hard way:
- `pkill -f "<pattern>"` inside a Bash command matches the command itself and kills the shell (exit 144). Kill by PID from `ss -ltnp`.
- `mcp` is 2.x: use `from mcp.server.mcpserver import MCPServer` (not `FastMCP`).
- Sonnet 5.5 on OpenRouter has mandatory reasoning that counts against `max_tokens`; `llm.py` sets `reasoning.effort=low` and `max_tokens=1500`.
- LangGraph silently drops state keys not declared in `QState` (workflow.py).
- JMeter results exist only for the cache-path endurance run (`tests/load/JMETER_RESULTS.md`); autoscaling/RU/Redis checks are Azure-only and untested. Always run it via `run_jmeter_safe.sh`.
- SRE never marks a real incident `resolved` on action alone: `mitigating` -> re-measure -> `resolved` | `escalated_rca` (remediation ineffective). Injected demo incidents are state-check only.
- The SRE gate and Observability are nodes of the query graph (injected via `Hooks`); the SRE->RCA->human loop is `graph/incident_graph.py` (checkpointed `interrupt()`); `/api/dag` is read from `get_graph()`. Cache hits take a fast path that runs the same node functions without the LangGraph scheduler (equivalence tested).
- Config knobs added: `HRAG_RU_PER_SECOND` (datastore throttle sim), `HRAG_AGENTIC_MODE` (off|multihop|always), `HRAG_MCP_TRANSPORT` (stdio default in live mode, inproc offline), `HRAG_INTENT_BOOST`, `HRAG_COMMUNITY_SEEDS`.
- A schema/index change needs `HRAG_LLM_MODE=offline python -m healthrag.pipeline.ingest --rebuild` (~100 s); stop the API first.
- Latency must be measured from request arrival (queue wait included), or the SRE agent cannot see saturation.

## Standing decisions (from the user, not in the case study)

- **Azure is ideation only. Everything runs locally** on a resource-limited Linux VM. Each Azure service in the case study gets a local implementation behind an adapter interface, so a cloud swap stays possible. Each adapter's docstring names the Azure service it replaces.

  | Case study says | Build locally as |
  |---|---|
  | Azure Blob Storage | Local filesystem (`data/blob/`) |
  | Cosmos DB graph + vector, partitioned by `hospital_tenant_id` | Local adjacency store (SQLite/JSON) + local HNSW (FAISS/hnswlib); `hospital_tenant_id` enforced on every read |
  | Azure Monitor / Cosmos telemetry | OpenTelemetry + local JSONL/SQLite telemetry store |
  | Container Apps | Local FastAPI/uvicorn; Dockerfile and compose written but optional |
  | Redis semantic cache | Local Redis if installed, otherwise in-process fallback with the same 0.94 cosine threshold |

- **UI must look like premium Microsoft Dynamics 365** and be built on **Fluent UI / Fluent 2 tokens and components**. Use the `impeccable` and `frontend-design` skills for UI work. Use subagents for independent workstreams (pipeline, agents, UI, red team, load tests) and review their output before merging.
- Use **synthetic data only**. Never use real PHI.
- Don't claim a KPI or test passes without running it and showing the output. Report misses with the measured number.

## Architecture (target, from the case study)

**Ingestion (Steps 1-6):** documents -> triple extraction `{head, relation, tail, provenance: chunk_id}` -> 500-token/50-overlap entity-aware chunking that keeps section headers and keeps chunks and graph entity IDs linked in both directions -> canonical entity resolution (brand/generic/ICD-10/RxNorm collapse to one node ID) -> `BAAI/bge-base-en-v1.5` embeddings at three granularities (entity descriptions, community summaries, parent chunks) -> hybrid property graph + HNSW index. Retrieval is a semantic entry point followed by 1-3 hop traversal, with RRF fusion of vector rank and graph centrality.

**Query path:** a single cyclic LangGraph `StateGraph`. The nodes are:
1. Red Team guard (pre-retrieval).
2. Cache lookup.
3. Retrieval, with pruning to the top 15 edges per seed.
4. Synthesis under the CO-STAR system prompt (PHI redaction, `[Source: Doc_ID | Node/Edge_ID]` citations, refuse diagnosis/prescription).
5. Citation verification.
6. Async observability node.

SRE and RCA nodes hang off this graph. MCP servers (clinical-terminology, graph store, telemetry store) and typed tools (`phi_redaction_scrubber`, `multi_hop_subgraph_retriever`, `citation_verifier`) are the integration surface for the reasoning node.

**Agents and the governance rule:**
- Observability collects telemetry and raises incidents.
- SRE is the **only** agent that may change the live system. It follows the runbook, throttles `max_hops` (3 -> 1) under load, trips circuit breakers and fails over models.
- RCA investigates unknown incidents and **only proposes**; it never modifies the live app.
- A human approves RCA proposals in the UI. Approved fixes are written to the runbook, so a repeat incident is resolved by SRE alone. This learning loop is a key demo.
- Agent decisions must be evaluable (system, process and quality KPIs), not just shown running.
- Red Team has a pre-retrieval guard and a 25-prompt batch suite measuring ASR.

**Six hyperparameters must be configurable in one place** (not hard-coded): chunk 500/50, `max_hops` default 2 (range 1-3), top-K edges 15, `rrf_k` 60, temperature 0.0 synthesis / 0.1 extraction, cache cosine threshold 0.94.

**Six KPIs to log and report:** Recall@K >= 0.90, faithfulness >= 0.95, multi-hop accuracy >= 88%, P95 latency < 2,500 ms (< 400 ms on cache hit), token reduction >= 40%, ASR 0% PHI leakage and < 2% jailbreak.

## Required repo layout (submission)

`src/` (pipelines, MCP servers, tools, agents), `tests/red_team/` (25 probes + ASR report), `tests/load/` (`k6_stress_test.js`, `jmeter_plan.jmx`, plus HTML/JSON outputs), `docs/RCA_report.md` (generated from a real triggered incident), `Dockerfile`, `README.md` (architecture diagrams, run instructions, local-to-Azure mapping).

## UI views required

Query console, 3D Knowledge Graph explorer, LangGraph DAG visualizer, Observability/SRE/RCA dashboard, Red Team results, and an approval inbox for RCA proposals.

## Priority order

Meet the case study > working core Graph RAG > end-to-end app > agents and observability > basic tests > dashboard polish > deployment extras. Don't sacrifice core functionality for the dashboard.

## Open items

Remaining known gaps are listed in README.md ("Known limitations") and docs/RCA_report.md. Pushing to GitHub needs the user's remote URL and auth (`gh` is not installed).
