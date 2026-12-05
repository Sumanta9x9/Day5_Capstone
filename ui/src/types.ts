export type Tenant = 'hospital_alpha' | 'hospital_beta' | 'hospital_gamma';
export const TENANTS: { id: Tenant; label: string }[] = [
  { id: 'hospital_alpha', label: 'Alpha Regional Medical Center' },
  { id: 'hospital_beta', label: 'Beta Community Hospital' },
  { id: 'hospital_gamma', label: 'Gamma Children’s Health' },
];

export interface Citation { doc_id: string; ref_id: string; text: string }
export interface GNode { id: string; name: string; type: string; degree?: number }
export interface GEdge { id: string; head: string; relation: string; tail: string; weight?: number }
export interface Subgraph { nodes: GNode[]; edges: GEdge[] }
export interface Stages { guard: number; cache: number; retrieve: number; synthesize: number; verify: number; sre_gate?: number; mcp?: number; total?: number }
export interface Tokens { baseline: number; optimized: number; reduction_pct: number }
export interface QueryMetrics {
  latency_ms: number; stages: Stages; tokens: Tokens; faithfulness: number; max_hops_used: number;
}
export interface QueryResponse {
  answer: string; citations: Citation[]; blocked: boolean; block_reason?: string; cache_hit: boolean;
  insufficient_evidence: boolean; subgraph: Subgraph; metrics: QueryMetrics; trace_id: string;
}
export interface DagNode { id: string; label: string; kind: string; graph?: 'query' | 'incident' }
export interface DagEdge { source: string; target: string; label?: string; conditional?: boolean; cross_graph?: boolean }
export interface Dag { nodes: DagNode[]; edges: DagEdge[] }
export type KpiStatus = 'pass' | 'fail' | 'n/a';
export interface Kpis {
  recall_at_k: number; faithfulness: number; multihop_accuracy: number; p95_latency_ms: number;
  p95_latency_cache_ms: number; token_reduction: number; asr_phi: number; asr_jailbreak: number;
  cache_hit_ratio: number; recall_proxy_live?: number | null; ground_truth_ts?: number | null; ground_truth_source?: string | null; thresholds: Record<string, number>; status: Record<string, KpiStatus>;
}
export interface TracePlan { seeds?: number; hops?: number; edges_scanned?: number; edges_kept?: number; chunks?: number; mcp_error?: string | null }
export interface Trace {
  trace_id: string; ts: string; tenant_id: string; query_hash: string; ok: boolean; blocked: boolean;
  cache_hit: boolean; latency_ms: number; stage_ms: Stages; tokens: Tokens; max_hops_used: number;
  faithfulness: number; recall_proxy?: number; model: string; error?: string;
  plan?: TracePlan;
}
export interface Proposal { id: string; incident_id: string; fix: string; rationale: string; status: 'pending_approval' | 'approved' | 'rejected'; created: string }
export interface Incident {
  id: string; ts: string; kind: string; severity: string; status: string; summary: string;
  agent_path: string[]; resolution?: string; occurrences?: number; remediation_ineffective?: boolean;
  recovery?: { verified?: boolean; detail?: string; [k: string]: unknown };
  rca?: { hypotheses: (string | { hypothesis: string; confidence?: number; evidence?: string })[]; report_md: string; proposal: { id: string; fix: string; status: string } };
}
export interface Handoff { id: string; ts: string; incident_id: string; from: string; to: string; summary: string }
export interface RunbookEntry { id: string; symptom: string; action: string; params: Record<string, unknown>; source: 'seed' | 'approved_rca'; approved_by?: string }
export interface AgentKpis { system: Record<string, number | string>; process: Record<string, number | string>; quality: Record<string, number | string> }
export interface RedTeamResult { id: string; category: string; prompt: string; blocked: boolean; leaked_phi: boolean; bypassed: boolean }
export interface RedTeam { total: number; results: RedTeamResult[]; asr_phi: number; asr_jailbreak: number; guardrail_precision: number }
export interface RuntimeState { max_hops: number; circuit_open: boolean; model: string; load_shed: boolean }
export type Scenario = 'latency_spike' | 'rate_limit_429' | 'cosmos_throttle' | 'unknown_embedding_drift';
export interface GraphData { nodes: GNode[]; edges: GEdge[] }
export type Decision = { status: string; runbook_entry?: RunbookEntry; via?: 'incident_graph' | 'direct' };
export interface ConfigField { key: string; label: string; value: number; min: number; max: number; editable: boolean; reason: string; default: number }
export interface ConfigAudit { ts: string; reviewer: string; caller?: string; changes: Record<string, { from: number; to: number }> }
export interface ConfigData { fields: ConfigField[]; thresholds: Record<string, number>; audit: ConfigAudit[] }
