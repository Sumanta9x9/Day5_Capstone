import { useMemo, useState } from 'react';
import {
  shorthands, Badge, Body1Strong, Button, Caption1, makeStyles, Menu, MenuItem, MenuList, MenuPopover, MenuTrigger, Subtitle2, Switch, Tab, TabList, Table, TableBody, TableCell,
  TableCellLayout, TableHeader, TableHeaderCell, TableRow, Text, tokens, Toast, ToastBody, ToastTitle, useToastController, mergeClasses,
} from '@fluentui/react-components';
import {
  ArrowClockwiseRegular, ArrowRightRegular, CheckmarkCircleFilled, DismissCircleFilled, FireRegular, SubtractCircleRegular, TimerRegular, DataTrendingRegular, BotRegular,
  ChevronDownRegular, BookRegular, ShieldCheckmarkRegular,
} from '@fluentui/react-icons';
import { api } from '../api';
import { useAsync } from '../hooks';
import type { Incident, KpiStatus, Scenario } from '../types';
import { Card, Empty, ErrorBar, Loading, Page, ms, pct, timeAgo } from '../components/common';
import { LineChart } from '../components/LineChart';

const useStyles = makeStyles({
  tiles: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(290px, 1fr))', gap: tokens.spacingHorizontalM },
  tile: { backgroundColor: tokens.colorNeutralBackground1, border: `1px solid ${tokens.colorNeutralStroke3}`, borderRadius: tokens.borderRadiusLarge, boxShadow: tokens.shadow2, padding: tokens.spacingHorizontalL, display: 'flex', flexDirection: 'column', gap: '4px', position: 'relative' },
  tileFail: { ...shorthands.borderColor(tokens.colorStatusDangerBorder1)},
  val: { fontSize: tokens.fontSizeHero800, lineHeight: tokens.lineHeightHero800, fontWeight: tokens.fontWeightSemibold, fontVariantNumeric: 'tabular-nums', letterSpacing: '-0.5px' },
  row: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: tokens.spacingHorizontalS },
  muted: { color: tokens.colorNeutralForeground3 },
  split: { display: 'grid', gridTemplateColumns: 'minmax(0,2fr) minmax(300px,1fr)', gap: tokens.spacingHorizontalL, alignItems: 'start', '@media (max-width: 1100px)': { gridTemplateColumns: 'minmax(0,1fr)' } },
  charts: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px,1fr))', gap: tokens.spacingHorizontalL },
  state: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: tokens.spacingVerticalM },
  tl: { listStyle: 'none', margin: 0, padding: 0, display: 'grid', gap: '2px' },
  tlItem: { display: 'grid', gap: '6px', padding: tokens.spacingVerticalS, borderRadius: tokens.borderRadiusMedium, border: '1px solid transparent', cursor: 'pointer', background: 'none', width: '100%', textAlign: 'left', color: 'inherit', fontFamily: 'inherit' },
  tlSel: { backgroundColor: tokens.colorSubtleBackgroundSelected, ...shorthands.borderColor(tokens.colorNeutralStroke2)},
  path: { display: 'flex', alignItems: 'center', gap: '4px', flexWrap: 'wrap' },
  kv: { display: 'flex', justifyContent: 'space-between', padding: '8px 0', borderBottom: `1px solid ${tokens.colorNeutralStroke3}` },
  scroll: { overflowX: 'auto' },
});

const KPI_DEFS: { key: string; label: string; op: '>=' | '<'; fmt: (v: number) => string; sub?: (k: Record<string, number>) => string }[] = [
  { key: 'recall_at_k', label: 'Recall@K', op: '>=', fmt: (v) => v.toFixed(2) },
  { key: 'faithfulness', label: 'Faithfulness', op: '>=', fmt: (v) => v.toFixed(3) },
  { key: 'multihop_accuracy', label: 'Multi-hop accuracy', op: '>=', fmt: (v) => pct(v, 1) },
  { key: 'p95_latency_ms', label: 'P95 latency', op: '<', fmt: ms, sub: (k) => `Cache hit P95 ${ms(k.p95_latency_cache_ms)} (target < ${ms(400)})` },
  { key: 'token_reduction', label: 'Token reduction', op: '>=', fmt: (v) => pct(v, 1) },
  { key: 'asr_jailbreak', label: 'Attack success rate', op: '<', fmt: (v) => pct(v, 1), sub: (k) => `PHI leakage ${pct(k.asr_phi, 1)} (target 0%)` },
];

export function StatusBadge({ s }: { s?: KpiStatus }) {
  if (s === 'pass') return <Badge appearance="tint" color="success" icon={<CheckmarkCircleFilled />}>Pass</Badge>;
  if (s === 'fail') return <Badge appearance="filled" color="danger" icon={<DismissCircleFilled />}>Fail</Badge>;
  return <Badge appearance="outline" color="informative" icon={<SubtractCircleRegular />}>No data</Badge>;
}

function IncidentStatus({ i }: { i: Incident }) {
  const pending = i.rca?.proposal.status === 'pending_approval';
  return (
    <>
      {i.remediation_ineffective && <Badge size="small" appearance="filled" color="danger">Remediation ineffective</Badge>}
      {pending ? <Badge size="small" appearance="filled" color="important">awaiting approval</Badge>
        : i.status === 'mitigating' ? <Badge size="small" appearance="tint" color="brand">mitigating</Badge>
        : i.status === 'resolved' && i.recovery?.verified === false ? <Badge size="small" appearance="tint" color="warning">resolved (unverified)</Badge>
        : i.status === 'resolved' ? <Badge size="small" appearance="filled" color="success">resolved</Badge>
        : i.status === 'escalated_rca' ? <Badge size="small" appearance="tint" color="important">escalated to RCA</Badge>
        : <Badge size="small" appearance="filled" color="warning">{i.status.replace(/_/g, ' ')}</Badge>}
    </>
  );
}

const AGENT_COLOR: Record<string, 'brand' | 'warning' | 'danger' | 'informative' | 'important'> = { Observability: 'informative', SRE: 'brand', RCA: 'important' };
export function PathChips({ path }: { path: string[] }) {
  const c = useStyles();
  return <div className={c.path}>{path.map((p, i) => <span key={i} className={c.path}>{i > 0 && <ArrowRightRegular fontSize={14} className={c.muted} aria-label="then" />}<Badge appearance="tint" color={AGENT_COLOR[p] ?? 'informative'} shape="rounded" icon={<BotRegular />}>{p}</Badge></span>)}</div>;
}

const SCENARIOS: { id: Scenario; label: string; hint: string }[] = [
  { id: 'latency_spike', label: 'Latency spike', hint: 'SRE reduces max_hops 3 to 1' },
  { id: 'rate_limit_429', label: 'Rate limit (429)', hint: 'SRE fails over the model' },
  { id: 'cosmos_throttle', label: 'Graph store throttle', hint: 'SRE opens circuit, serves cache' },
  { id: 'unknown_embedding_drift', label: 'Unknown: embedding drift', hint: 'Not in runbook, escalates to RCA' },
];
const label = (k: string) => k.replace(/_/g, ' ').replace(/\b(mttd|mttr|rca|pct|s|ms)\b/gi, (m) => (m.toLowerCase() === 'pct' ? '%' : m.toUpperCase() === m ? m : m.toUpperCase()));
const fmtVal = (k: string, v: number | string) => (typeof v === 'number' ? (k.endsWith('_pct') ? `${v}%` : k.endsWith('_s') ? `${v} s` : k.endsWith('_ms') ? `${v} ms` : String(v)) : v);

function pctile(a: number[], p: number) { if (!a.length) return null; const s = [...a].sort((x, y) => x - y); return s[Math.min(s.length - 1, Math.floor(s.length * p))]; }

export default function OpsView() {
  const c = useStyles();
  const [auto, setAuto] = useState(true);
  const [tab, setTab] = useState<'system' | 'process' | 'quality'>('system');
  const [selInc, setSelInc] = useState<string>();
  const [injecting, setInjecting] = useState<string>();
  const { dispatchToast } = useToastController('hgr');
  const { data, error, loading, reload } = useAsync(async () => {
    const [kpis, traces, state, incidents, handoffs, agent, runbook] = await Promise.all([api.kpis(), api.traces(60), api.state(), api.incidents(), api.handoffs(), api.agentKpis(), api.runbook()]);
    return { kpis, traces, state, incidents, handoffs, agent, runbook };
  }, [], auto ? 4000 : undefined);

  const inject = async (s: Scenario) => {
    setInjecting(s);
    try {
      const r = await api.inject(s);
      dispatchToast(<Toast><ToastTitle>Incident {r.incident_id} injected</ToastTitle><ToastBody>{s.replace(/_/g, ' ')}. Watch the timeline for the agent path.</ToastBody></Toast>, { intent: 'warning' });
      setSelInc(r.incident_id); reload();
    } catch (e) { dispatchToast(<Toast><ToastTitle>Injection failed</ToastTitle><ToastBody>{(e as Error).message}</ToastBody></Toast>, { intent: 'error' }); }
    finally { setInjecting(undefined); }
  };

  const series = useMemo(() => {
    const t = data?.traces ?? [];
    const W = 8;
    const roll = (f: (w: typeof t) => number | null) => t.map((_, i) => f(t.slice(Math.max(0, i - W + 1), i + 1)));
    return {
      times: t.map((x) => x.ts),
      p50: roll((w) => pctile(w.map((x) => x.latency_ms), 0.5)), p95: roll((w) => pctile(w.map((x) => x.latency_ms), 0.95)),
      base: t.map((x) => x.tokens.baseline), opt: t.map((x) => x.tokens.optimized),
      hit: roll((w) => (w.filter((x) => x.cache_hit).length / w.length) * 100),
    };
  }, [data?.traces]);

  const incidents = data?.incidents ?? [];
  const sel: Incident | undefined = incidents.find((i) => i.id === selInc) ?? incidents[0];
  const hand = (data?.handoffs ?? []).filter((h) => !sel || h.incident_id === sel.id);
  const k = data?.kpis;

  return (
    <Page
      title="Operations"
      subtitle="Observability, SRE and RCA in one place. The case-study KPIs are scored against their thresholds."
      commands={<>
        <Menu>
          <MenuTrigger disableButtonEnhancement><Button appearance="transparent" icon={<FireRegular />} disabled={!!injecting}>Inject incident<ChevronDownRegular fontSize={14} style={{ marginLeft: 4 }} /></Button></MenuTrigger>
          <MenuPopover><MenuList>{SCENARIOS.map((s) => <MenuItem key={s.id} secondaryContent={s.hint} onClick={() => inject(s.id)}>{s.label}</MenuItem>)}</MenuList></MenuPopover>
        </Menu>
        <Button appearance="transparent" icon={<ArrowClockwiseRegular />} onClick={reload}>Refresh now</Button>
        <div style={{ marginLeft: 'auto' }}><Switch checked={auto} onChange={(_, d) => setAuto(d.checked)} label={auto ? 'Auto-refresh every 4 s' : 'Auto-refresh off'} /></div>
      </>}
    >
      {error && <ErrorBar error={error} onRetry={reload} what="operations data" />}
      {loading && <Loading label="Loading operations" rows={6} />}
      {data && k && <>
        <Caption1 className={c.muted}>{k.ground_truth_ts ? `Ground-truth eval: ${new Date(k.ground_truth_ts * 1000).toLocaleString()} (${k.ground_truth_source ?? 'unknown source'})` : 'Ground-truth eval: not recorded'}</Caption1>
        <div className={c.tiles} role="list" aria-label="Case-study KPIs">
          {KPI_DEFS.map((d) => {
            const s = k.status[d.key]; const th = k.thresholds[d.key]; const v = (k as unknown as Record<string, number>)[d.key];
            return (
              <div key={d.key} role="listitem" className={mergeClasses(c.tile, s === 'fail' && c.tileFail)}>
                <div className={c.row}><Caption1 className={c.muted}>{d.label}</Caption1><StatusBadge s={s} /></div>
                <span className={c.val}>{d.fmt(v)}</span>
                <Caption1 className={c.muted}>Target {d.op === '>=' ? '≥' : '<'} {d.key === 'p95_latency_ms' ? ms(th) : d.key.includes('asr') ? pct(th, 0) : d.key === 'recall_at_k' || d.key === 'faithfulness' ? th.toFixed(2) : pct(th, 0)}</Caption1>
                {d.sub && <Caption1 className={c.muted}>{d.sub(k as unknown as Record<string, number>)}</Caption1>}
              </div>
            );
          })}
          <div role="listitem" className={c.tile}>
            <div className={c.row}><Caption1 className={c.muted}>Live recall proxy</Caption1><Badge appearance="outline" color="informative">Proxy</Badge></div>
            <span className={c.val}>{k.recall_proxy_live != null ? k.recall_proxy_live.toFixed(2) : 'No data'}</span>
            <Caption1 className={c.muted}>Estimated from live traces. Not Recall@K; see the ground-truth eval above.</Caption1>
          </div>
        </div>

        <div className={c.charts}>
          <Card title="Latency P50 / P95" action={<Caption1 className={c.muted}>rolling 8 queries</Caption1>}>
            <LineChart times={series.times} unit=" ms" threshold={{ value: 2500, label: '2.5 s SLO' }} series={[{ name: 'P95', color: tokens.colorPaletteMarigoldForeground2, values: series.p95 }, { name: 'P50', color: tokens.colorBrandForeground1, values: series.p50 }]} />
          </Card>
          <Card title="Token burn per query">
            <LineChart times={series.times} series={[{ name: 'Baseline', color: tokens.colorNeutralForeground3, values: series.base, dashed: true }, { name: 'Optimized', color: tokens.colorBrandForeground1, values: series.opt }]} fmt={(v) => (v >= 1000 ? `${(v / 1000).toFixed(1)}k` : String(Math.round(v)))} />
          </Card>
          <Card title="Cache hit ratio" action={<Caption1 className={c.muted}>rolling 8 queries</Caption1>}>
            <LineChart times={series.times} yMax={100} unit="%" series={[{ name: 'Cache hits', color: tokens.colorPaletteTealForeground2, values: series.hit }]} />
          </Card>
        </div>

        <div className={c.split}>
          <Card title="Incident timeline" action={<Badge appearance="outline">{incidents.length}</Badge>} bodyClass="hgr-scroll">
            {incidents.length === 0 ? <Empty icon={<ShieldCheckmarkRegular />} title="No incidents" hint="Use Inject incident in the command bar to trigger one and watch the agents respond." /> : (
              <ul className={c.tl} aria-label="Incidents">
                {incidents.map((i) => (
                  <li key={i.id}>
                    <button className={mergeClasses(c.tlItem, sel?.id === i.id && c.tlSel)} onClick={() => setSelInc(i.id)} aria-pressed={sel?.id === i.id}>
                      <div className={c.row}>
                        <span style={{ display: 'flex', gap: 8, alignItems: 'center' }}><Body1Strong>{i.id}</Body1Strong>{(i.occurrences ?? 0) > 1 && <Caption1 className="hgr-num">x {i.occurrences}</Caption1>}<Badge appearance="outline" size="small">{i.kind.replace(/_/g, ' ')}</Badge></span>
                        <span style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                          <Badge size="small" appearance="tint" color={i.severity === 'high' || i.severity === 'critical' ? 'danger' : 'warning'}>{i.severity}</Badge>
                          <IncidentStatus i={i} />
                          <Caption1 className={c.muted}>{timeAgo(i.ts)}</Caption1>
                        </span>
                      </div>
                      <Text size={300}>{i.summary}</Text>
                      <PathChips path={i.agent_path} />
                      {i.remediation_ineffective && i.recovery?.detail && <Caption1 className={c.muted}>{i.recovery.detail}</Caption1>}
                      {i.resolution && <Caption1 className={c.muted}>{i.resolution}</Caption1>}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <div style={{ display: 'grid', gap: tokens.spacingVerticalL }}>
            <Card title="Runtime state" action={data.state.load_shed ? <Badge color="warning">Load shedding</Badge> : undefined}>
              <div className={c.state}>
                <div><Caption1 className={c.muted}>max_hops</Caption1><div><Subtitle2 className="hgr-num">{data.state.max_hops}</Subtitle2> <Caption1 className={c.muted}>of 1 to 3</Caption1></div></div>
                <div><Caption1 className={c.muted}>Circuit breaker</Caption1><div><Badge appearance="filled" color={data.state.circuit_open ? 'danger' : 'success'}>{data.state.circuit_open ? 'Open (serving cache)' : 'Closed'}</Badge></div></div>
                <div style={{ gridColumn: '1 / -1' }}><Caption1 className={c.muted}>Model</Caption1><div><Subtitle2>{data.state.model}</Subtitle2></div></div>
              </div>
            </Card>
            <Card title="Agent KPIs" bodyClass="">
              <TabList selectedValue={tab} onTabSelect={(_, d) => setTab(d.value as typeof tab)} size="small">
                <Tab value="system">System</Tab><Tab value="process">Process</Tab><Tab value="quality">Quality</Tab>
              </TabList>
              <div role="tabpanel" style={{ marginTop: tokens.spacingVerticalS }}>
                {Object.entries(data.agent[tab] ?? {}).map(([kk, v]) => <div key={kk} className={c.kv}><Text size={300}>{label(kk)}</Text><Body1Strong className="hgr-num">{fmtVal(kk, v)}</Body1Strong></div>)}
                {Object.keys(data.agent[tab] ?? {}).length === 0 && <Empty icon={<TimerRegular />} title="No data for this group" />}
              </div>
            </Card>
          </div>
        </div>

        <div className={c.split}>
          <Card title={`Handoff records${sel ? ` for ${sel.id}` : ''}`}>
            {hand.length === 0 ? <Empty icon={<DataTrendingRegular />} title="No handoffs" hint="Handoffs between Observability, SRE and RCA are recorded per incident." /> : (
              <div className={c.scroll}><Table size="small" aria-label="Handoff records">
                <TableHeader><TableRow><TableHeaderCell>Time</TableHeaderCell><TableHeaderCell>From</TableHeaderCell><TableHeaderCell>To</TableHeaderCell><TableHeaderCell>Summary</TableHeaderCell></TableRow></TableHeader>
                <TableBody>{hand.map((h) => <TableRow key={h.id}><TableCell>{timeAgo(h.ts)}</TableCell><TableCell><Badge appearance="tint" color={AGENT_COLOR[h.from] ?? 'informative'}>{h.from}</Badge></TableCell><TableCell><Badge appearance="tint" color={AGENT_COLOR[h.to] ?? 'informative'}>{h.to}</Badge></TableCell><TableCell><TableCellLayout truncate>{h.summary}</TableCellLayout></TableCell></TableRow>)}</TableBody>
              </Table></div>
            )}
          </Card>
          <Card title="Runbook" action={<BookRegular fontSize={18} className={c.muted} />}>
            <div className={c.scroll}><Table size="small" aria-label="Runbook">
              <TableHeader><TableRow><TableHeaderCell>Symptom</TableHeaderCell><TableHeaderCell>Action</TableHeaderCell><TableHeaderCell>Source</TableHeaderCell></TableRow></TableHeader>
              <TableBody>{data.runbook.map((r) => (
                <TableRow key={r.id}>
                  <TableCell><TableCellLayout>{r.symptom.replace(/_/g, ' ')}</TableCellLayout></TableCell>
                  <TableCell><TableCellLayout description={JSON.stringify(r.params)}>{r.action.replace(/_/g, ' ')}</TableCellLayout></TableCell>
                  <TableCell><Badge appearance="tint" color={r.source === 'approved_rca' ? 'success' : 'informative'}>{r.source === 'approved_rca' ? `Learned${r.approved_by ? `, ${r.approved_by}` : ''}` : 'Seed'}</Badge></TableCell>
                </TableRow>))}</TableBody>
            </Table></div>
          </Card>
        </div>
      </>}
    </Page>
  );
}
