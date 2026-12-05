import { useSyncExternalStore } from 'react';
import { mock } from './mock';
import type {
  AgentKpis, ConfigData, Dag, Decision, GraphData, Handoff, Incident, Kpis, Proposal, QueryResponse, RedTeam, RunbookEntry,
  RuntimeState, Scenario, Tenant, Trace,
} from './types';

/** 'live' = FastAPI reachable, 'mock' = bundled synthetic data, 'probing' = deciding. */
export type ApiMode = 'probing' | 'live' | 'mock';
let mode: ApiMode = import.meta.env.VITE_MOCK === '1' ? 'mock' : 'probing';
const listeners = new Set<() => void>();
const setMode = (m: ApiMode) => { if (mode !== m) { mode = m; listeners.forEach((l) => l()); } };
export const useApiMode = () => useSyncExternalStore((cb) => { listeners.add(cb); return () => listeners.delete(cb); }, () => mode);
export const forceMock = (on: boolean) => { mode = on ? 'mock' : 'probing'; listeners.forEach((l) => l()); probe = null; };

export class ApiError extends Error { constructor(public status: number, message: string) { super(message); } }

let probe: Promise<void> | null = null;
function ensureMode(): Promise<void> {
  if (mode !== 'probing') return Promise.resolve();
  probe ??= (async () => {
    try {
      const ctl = new AbortController();
      const t = setTimeout(() => ctl.abort(), 2500);
      const r = await fetch('/api/state', { signal: ctl.signal });
      clearTimeout(t);
      const ct = r.headers.get('content-type') ?? '';
      setMode(r.ok && ct.includes('json') ? 'live' : 'mock');
    } catch { setMode('mock'); }
  })();
  return probe;
}

async function http<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, { headers: { 'Content-Type': 'application/json' }, ...init });
  if (!r.ok) {
    let detail = r.statusText;
    try { const j = await r.json(); detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail ?? j); } catch { /* keep */ }
    throw new ApiError(r.status, detail);
  }
  return normaliseTimes(await r.json()) as T;
}

/** The backend sends epoch seconds (time.time()); the views expect ISO strings. Convert `ts`/`created` fields in place. */
function normaliseTimes(x: unknown): unknown {
  if (Array.isArray(x)) return x.map(normaliseTimes);
  if (x && typeof x === 'object') {
    const o = x as Record<string, unknown>;
    for (const k of Object.keys(o)) {
      if ((k === 'ts' || k === 'created') && typeof o[k] === 'number') o[k] = new Date((o[k] as number) * 1000).toISOString();
      else o[k] = normaliseTimes(o[k]);
    }
  }
  return x;
}

/** Run live call; on a network failure (not an HTTP error) degrade to mock so views stay demoable. */
async function call<T>(live: () => Promise<T>, fake: () => Promise<T>): Promise<T> {
  await ensureMode();
  if (mode === 'mock') return fake();
  try { return await live(); } catch (e) {
    if (e instanceof TypeError) { setMode('mock'); return fake(); }
    throw e;
  }
}
const q = (o: Record<string, string | number | undefined>) => {
  const p = new URLSearchParams();
  Object.entries(o).forEach(([k, v]) => v !== undefined && p.set(k, String(v)));
  const s = p.toString();
  return s ? `?${s}` : '';
};

export const api = {
  query: (body: { query: string; hospital_tenant_id: Tenant; max_hops?: number }) =>
    call<QueryResponse>(() => http('/query', { method: 'POST', body: JSON.stringify(body) }), () => mock.query(body)),
  graph: (tenant: Tenant, limit = 320) =>
    call<GraphData>(() => http(`/graph${q({ tenant, limit })}`), () => mock.graph(tenant, limit)),
  dag: () => call<Dag>(() => http('/dag'), () => mock.dag()),
  kpis: () => call<Kpis>(() => http('/kpis'), () => mock.kpis()),
  traces: (n = 50) => call<Trace[]>(() => http(`/traces${q({ n })}`), () => mock.traces(n)),
  incidents: () => call<Incident[]>(() => http('/incidents'), () => mock.incidents()),
  handoffs: (incident_id?: string) => call<Handoff[]>(() => http(`/handoffs${q({ incident_id })}`), () => mock.handoffs(incident_id)),
  inject: (scenario: Scenario) =>
    call<{ incident_id: string }>(() => http('/admin/inject', { method: 'POST', body: JSON.stringify({ scenario }) }), () => mock.inject(scenario)),
  proposals: () => call<Proposal[]>(() => http('/proposals'), () => mock.proposals()),
  decide: (id: string, action: 'approve' | 'reject', reviewer: string) =>
    call<Decision>(
      () => http(`/proposals/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: JSON.stringify({ reviewer }) }),
      () => mock.decide(id, action, reviewer)),
  runbook: () => call<RunbookEntry[]>(() => http('/runbook'), () => mock.runbook()),
  agentKpis: () => call<AgentKpis>(() => http('/agent-kpis'), () => mock.agentKpis()),
  redteam: () => call<RedTeam>(() => http('/redteam'), () => mock.redteam()),
  config: () => call<ConfigData>(() => http('/config'), () => mock.config()),
  putConfig: (changes: Record<string, number>, reviewer: string) =>
    call<{ status: string; entry?: unknown }>(() => http('/config', { method: 'PUT', body: JSON.stringify({ changes, reviewer }) }), () => mock.putConfig(changes, reviewer)),
  state: () => call<RuntimeState>(() => http('/state'), () => mock.state()),
};
