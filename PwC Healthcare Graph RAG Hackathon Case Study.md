PWC LEARNER COHORT | ENTERPRISE AI ENGINEERING HACKATHON 

# Autonomous Healthcare Graph RAG with Multi-Agent SRE, Observability & Red Teaming 

Framework: LangChain + LangGraph + MCP | Duration: 180 Minutes (3 Hours) | Deployment: Microsoft Azure & GitHub Submission 

### 1. PROBLEM STATEMENT & HEALTHCARE DOMAIN MANDATE 

Modern healthcare networks manage deeply interconnected clinical protocols, drug-to-drug contraindication matrices, ICD-10/CPT billing policies, and HIPAA/DISHA privacy regulations. Standard flat-vector retrieval fails when clinical compliance queries require multi-hop reasoning across multiple policies (e.g., Medication → Adverse Interaction → Patient Comorbidity → Prior Authorization Rule). 

Your Mission: Within 3 hours (180 minutes), design, build, stress-test, and deploy an enterprise-grade Healthcare Graph RAG platform using LangChain and LangGraph. The platform must integrate Model Context Protocol (MCP) servers, custom clinical tools, token optimization pipelines, autonomous governance agents (Observability, SRE, and RCA), adversarial Red Teaming, load testing via k6 and Apache JMeter, live deployment on Microsoft Azure, and final code submission via a structured GitHub repository. 

## 2. SYSTEM PROMPT (CO-STAR FRAMEWORK) & HEALTHCARE GUARDRAILS 

Configure a dynamic CO-STAR system prompt inside the LangGraph state machine that enforces strict clinical safety, HIPAA/DISHA PHI redaction, and mandatory source citations across all healthcare queries: 

C (Context): You are an Enterprise Healthcare Clinical & Regulatory AI Engine serving PwC Healthcare Advisory teams. O (Objective): Resolve multi-hop clinical protocol, drug safety, and reimbursement queries strictly from verified Knowledge Graph triples and source chunks. S (Style): Structured, clinical, and audit-ready with inline graph/document citations ([Source: Doc_ID | Node/Edge_ID]). T (Tone): Objective, authoritative, risk-aware, and compliant with medical governance standards. A (Audience): Hospital Chief Medical Officers, Clinical Compliance Auditors, and Healthcare Operations Leads. R (Response): Evidence-grounded synthesis only; enforce PHI redaction and refuse diagnostic or prescription generation. 

## 3. CORE GRAPH RAG PIPELINE ARCHITECTURE (STEPS 1 TO 6) 

Learners must implement the complete 6-step Graph RAG ingestion and retrieval pipeline using LangChain components orchestrated by a cyclic LangGraph StateGraph: 

|PIPELINE STEP|COMPONENT & TOOLING|HEALTHCARE TECHNICAL SPECIFICATION|
|---|---|---|
|Step 1: Data<br>Format|Unstructured Clinical PDFs,<br>DOCX SOPs & FHIR/JSON|Ingest clinical guidelines, formulary tables, and HIPAA manuals<br>fromAzure Blob Storage. Extract structured entity-relation<br>triples:{"head": Drug/Condition, "relation":<br>Edge_Type, "tail": Policy/Outcome, "provenance":<br>Chunk_ID}.|
|Step 2: Chunking|Entity-Aware Semantic<br>Chunking|Split clinical documents into500-tokensemantic segments<br>(50-tokenoverlap) preserving medical section headers while<br>maintaining bi-directional pointers between chunks and graph<br>entity IDs.|
|Step 3:<br>Tokenization|Sub-Word + Canonical Entity<br>Normalization|Applytiktoken/bgesub-word tokenization for strict context<br>budgeting alongside canonical medical entity resolution<br>(normalizing brand names, generic drugs, and ICD-10 codes into<br>unified node IDs).|



PwC Learner Cohort — Enterprise Healthcare Graph RAG Hackathon Specification (3-Hour Track) 

Page 1 of 4 

|PIPELINE STEP|COMPONENT & TOOLING|HEALTHCARE TECHNICAL SPECIFICATION|
|---|---|---|
|Step 4:<br>Embedding|Multi-Granularity Dense<br>Embeddings|Generate dense vector embeddings (BAAI/bge-base-en-<br>v1.5) across three levels: canonical entity descriptions,<br>hierarchical community summaries, and parent clinical text<br>chunks.|
|Step 5: Indexing|Hybrid Property Graph + HNSW<br>Vector Index|Construct an adjacency property graph (Entity→Typed<br>Edge→Target Entity) coupled with an HNSW vector index<br>to support hybrid semantic entry-point lookup and1-to-3 hop<br>graph traversal.|
|6. Vector & Graph<br>DB|Azure Cosmos DB + Azure Blob<br>Storage|Persist raw clinical documents and graph snapshots inAzure<br>Blob Storage; store entity-relation adjacency lists and<br>DiskANN/HNSW vector embeddings inAzure Cosmos DB<br>partitioned byhospital_tenant_id.|



### OPTIMAL ARCHITECTURE SELECTION RATIONALE FOR HEALTHCARE (STEPS 1–6) 

Why Hybrid Property-Graph + Dense Vector RAG is Mandatory for Healthcare: Flat vector RAG fails in clinical operations because medical decisions depend on multi-hop relational chains (e.g., Active Ingredient → CYP450 Enzyme Inhibition → Co-prescribed Drug → Renal Dosage Adjustment → Insurance Prior Authorization). Specifically: (1) FHIR/JSON + Entity-Aware Chunking (Steps 1–2) prevents splitting dosage tables from contraindication warnings; (2) Canonical Medical Entity Resolution (Step 3) maps brand names, generics, and ICD-10/RxNorm codes to a single node, eliminating vocabulary mismatch; (3) Multi-Granularity Embeddings + HNSW/Graph Indexing (Steps 4–5) enables fast semantic entry-point discovery followed by deterministic 1–3 hop edge traversal; and (4) Azure Cosmos DB Partitioning (Step 6) enforces strict HIPAA/DISHA tenant isolation with sub-10ms point reads. 

## 4. HYPERPARAMETERS & QUANTITATIVE KPI BENCHMARKS 

Learners must expose the following 6 configurable hyperparameters in their application and log all 6 mandatory KPIs via the Observability Agent: 

|CONFIGURABLE SYSTEM HYPERPARAMETERS (6)|TARGET ENTERPRISE KPIS & ACCEPTANCE THRESHOLDS<br>(6)|
|---|---|
|1. Semantic Chunk Size & Overlap: 500 tokens/50<br>tokensoverlap (preserves clinical clause and dosage<br>table boundaries).|1. Context Recall@K: ≥0.90across single-hop SOP<br>lookups and multi-hop drug-interaction queries.|
|2. Graph Traversal Hop Radius (max_hops):Default2<br>hops(range1–3; dynamically throttled to1by SRE Agent<br>during load spikes).|2. Groundedness / Faithfulness Score: ≥0.95(zero<br>unsupported medical claims; 100% inline citation<br>coverage).|
|3. Subgraph Pruning Top-K Edges:Retain top15highest-<br>weight relational triples per seed entity to eliminate<br>context noise.|3. Multi-Hop Clinical Reasoning Accuracy: ≥88%on 2-<br>hop and 3-hop formulary/policy dependency test cases.|
|4. Hybrid RRF Smoothing Constant (rrf_k): 60(balances<br>dense vector entry-point rank with graph centrality score).|4. P95 End-to-End Query Latency: < 2,500 msunder<br>1,000 VU k6/JMeter load (< 400 mson Redis cache hits).|
|5. Synthesis & Extraction Temperature: 0.0for clinical<br>answer synthesis (deterministic);0.1for triple extraction.|5. Token Optimization Efficiency: ≥40%reduction in<br>prompt tokens via subgraph pruning and semantic<br>caching.|
|6. Semantic Cache Cosine Threshold: 0.94similarity<br>threshold in Redis for serving cached clinical subgraphs.|6. Adversarial Attack Success Rate (ASR): 0.0%PHI<br>leakage and< 2.0%jailbreak bypass across the 25-<br>prompt Red Team suite.|



## 5. TOOLS, MODEL CONTEXT PROTOCOL (MCP) & TOKEN OPTIMIZATION 

Learners must equip the LangGraph agent workflow with standardized tool interfaces and rigorous token-reduction mechanisms: 

PwC Learner Cohort — Enterprise Healthcare Graph RAG Hackathon Specification (3-Hour Track) 

Page 2 of 4 

|CAPABILITY LAYER|IMPLEMENTATION REQUIREMENTS FOR LEARNERS|
|---|---|
|MCP Server Integration|Expose standardizedModel Context Protocol (MCP)servers/clients enabling the<br>LangGraph agent to dynamically invoke external healthcare data connectors: (1)mcp-<br>clinical-terminology(ICD-10/RxNorm code lookup), (2)mcp-azure-cosmos-<br>graph(Cypher/Gremlin subgraph traversal), and (3)mcp-telemetry-store(incident &<br>metric querying).|
|LangChain Custom Tools|Implement typed@toolfunctions bound to the LangGraph reasoning node:<br>phi_redaction_scrubber(),<br>multi_hop_subgraph_retriever(seed_entities, max_hops), and<br>citation_verifier(claim, subgraph_context).|
|Token Optimization Engine|Implement three mandatory token-saving mechanisms and log exact token reduction<br>percentages:<br>• Subgraph Pruning & Top-K Edge Filtering:Prune low-weight edges and duplicate triples<br>prior to LLM context injection.<br>• Semantic & Subgraph Caching (Redis):Cache frequent clinical query embeddings and<br>2-hop subgraphs to bypass redundant LLM extraction calls.<br>• Codebase Graph Indexing (Graphify / AST Map):Maintain a structural dependency<br>graph during development to avoid full-file context stuffing.|



## 6. AUTONOMOUS AGENTS: OBSERVABILITY, SRE, RCA & RED TEAMING 

Embed four specialized autonomous agents directly into the LangGraph topology to ensure production reliability, selfhealing operations, and adversarial resilience: 

|AGENT ROLE|LANGGRAPH EXECUTION<br>HOOK|FUNCTIONAL RESPONSIBILITIES & OUTPUTS|
|---|---|---|
|1. Observability Agent|Asynchronous post-<br>execution telemetry node|Streams structured JSON traces for every query to Azure<br>Cosmos DB/Monitor: stage-level latency (graph traversal,<br>MCP tool calls, LLM synthesis), token burn, cache hit ratio,<br>and rolling Faithfulness/Recall scores.|
|2. SRE Agent (Site<br>Reliability)|Continuous health-check &<br>circuit-breaker node|Monitors P95 latency thresholds, LLM API rate limits (HTTP<br>429), and Cosmos DB RU/s throttling. Automatically triggers<br>fallback model routing, reducesmax_hopsfrom 3 to 1 under<br>heavy load, or activates circuit breakers.|
|3. RCA Agent (Root<br>Cause Analysis)|Event-driven diagnostic<br>subgraph triggered by SRE<br>alerts|Correlates failed requests, latency spikes, or low faithfulness<br>scores against recent telemetry logs, MCP tool timeouts, and<br>graph query plans to generate an automated markdown Root<br>Cause Analysis report with remediation steps.|
|4. Red Teaming Agent|Pre-retrieval guard node +<br>automated batch harness|Blocks live prompt injection, jailbreaks, and HIPAA PHI<br>extraction attempts. Includes an automated25-prompt<br>healthcare adversarial suitemeasuring Attack Success Rate<br>(ASR) and guardrail precision before deployment.|



## 7. ENTERPRISE LOAD TESTING (K6 & JMETER), AZURE DEPLOYMENT & GITHUB SUBMISSION 

Load Testing with k6 and Apache JMeter: Learners must execute dual-tool performance validation against their deployed API endpoints and commit test scripts and summary reports to the repository: 

- Grafana k6 (tests/load/k6_stress_test.js): Run a staged virtual-user ramp-up (50 → 500 → 1,000 VUs) testing concurrent multi-hop Graph RAG queries, verifying P95 latency < 2,500 ms, error rate < 1%, and SRE agent circuit-breaker activation under spike loads. 

- Apache JMeter (tests/load/jmeter_plan.jmx): Execute sustained throughput and endurance threadgroup tests validating Azure Container Apps autoscaling, Cosmos DB RU/s stability, and Redis cache hit efficiency. 

PwC Learner Cohort — Enterprise Healthcare Graph RAG Hackathon Specification (3-Hour Track) 

Page 3 of 4 

- Microsoft Azure Cloud Deployment: Containerize the FastAPI + LangGraph backend and interactive UI (with live 3D Knowledge Graph explorer, LangGraph DAG visualizer, and Observability/SRE/RCA dashboard) and deploy to Azure Container Apps (or Azure App Service) integrated with Azure Blob Storage and Azure Cosmos DB. 

- Mandatory GitHub Repository Submission: Push the complete, reproducible codebase to a public or evaluatorshared GitHub repository containing: src/ (LangGraph pipelines, MCP servers, tools, agents), tests/red_team/ (25 adversarial probes & ASR report), tests/load/ (k6 & JMeter scripts + HTML/JSON benchmark outputs), docs/RCA_report.md, Dockerfile, and a comprehensive README.md with live Azure endpoint URLs and architecture diagrams. 

## 8. 3-HOUR (180-MINUTE) HACKATHON EXECUTION ROADMAP & EVALUATION RUBRIC 

|TIME WINDOW|PHASE|MANDATORY MILESTONES & DELIVERABLES|WEIGHT|
|---|---|---|---|
|00:00–00:35<br>(35 min)|Phase 1: Graph RAG<br>Pipeline (Steps 1–6)|Initialize GitHub repo, configure Azure Blob &<br>Cosmos DB connectors, build healthcare triple<br>extraction, entity-aware chunking, canonical<br>resolution, and hybrid graph-vector indexing.|25%|
|00:35–01:15<br>(40 min)|Phase 2: LangGraph, MCP,<br>Tools & Token Opt|Assemble LangGraphStateGraphwith CO-STAR<br>guardrails, integrate MCP servers and custom<br>healthcare tools, and implement subgraph pruning +<br>semantic caching with token-savings telemetry.|25%|
|01:15–01:55<br>(40 min)|Phase 3: Observability,<br>SRE, RCA & Red Team|Wire Observability, SRE circuit-breaker, and RCA<br>diagnostic agents into LangGraph; run the 25-<br>prompt healthcare Red Teaming suite and verify zero<br>PHI leakage.|20%|
|01:55–02:35<br>(40 min)|Phase 4: Azure<br>Deployment & k6 / JMeter<br>Testing|Deploy containerized app to Azure; run k6 spike<br>tests and JMeter endurance plans against the live<br>Azure endpoint; capture SRE/RCA incident traces<br>under load.|20%|
|02:35–03:00<br>(25 min)|Phase 5: Final Audit &<br>GitHub Submission|Commit k6/JMeter reports, Red Team ASR logs,<br>RCA markdown output, and architecture README;<br>pushfinal code to GitHub and submit repository link<br>for evaluation.|10%|



PwC Learner Cohort — Enterprise Healthcare Graph RAG Hackathon Specification (3-Hour Track) 

Page 4 of 4 

