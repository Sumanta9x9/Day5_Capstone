import { useEffect, useMemo, useRef, useState } from 'react';
import ForceGraph3D from 'react-force-graph-3d';
import ForceGraph2D from 'react-force-graph-2d';
import {
  Badge, Body1Strong, Button, Caption1, Dropdown, Field, Input, makeStyles, MessageBar, MessageBarBody, Option, Slider, Switch, Text,
  tokens, ToggleButton, Tooltip, Subtitle2, Divider, MessageBarTitle,
} from '@fluentui/react-components';
import { Cube20Regular, ArrowClockwiseRegular, SearchRegular, Square20Regular, ZoomFitRegular, CursorRegular } from '@fluentui/react-icons';
import { api } from '../api';
import { useAsync } from '../hooks';
import { setStore, useStore } from '../store';
import { TENANTS, type GEdge, type GNode, type Tenant } from '../types';
import { ENTITY_TOKENS, ENTITY_TYPES, resolveToken } from '../theme';
import { Card, ErrorBar, Loading, Page } from '../components/common';

const useStyles = makeStyles({
  layout: { display: 'grid', gridTemplateColumns: 'minmax(0,1fr) 320px', gap: tokens.spacingHorizontalL, flex: 1, minHeight: '520px', '@media (max-width: 1000px)': { gridTemplateColumns: 'minmax(0,1fr)' } },
  stage: { position: 'relative', borderRadius: tokens.borderRadiusLarge, overflow: 'hidden', border: `1px solid ${tokens.colorNeutralStroke3}`, boxShadow: tokens.shadow2, backgroundColor: tokens.colorNeutralBackground1, minHeight: '520px' },
  overlay: { position: 'absolute', left: tokens.spacingHorizontalM, bottom: tokens.spacingVerticalM, zIndex: 2, display: 'flex', flexWrap: 'wrap', gap: '6px 14px', maxWidth: 'calc(100% - 24px)', padding: `${tokens.spacingVerticalS} ${tokens.spacingHorizontalM}`, backgroundColor: tokens.colorNeutralBackground1, borderRadius: tokens.borderRadiusMedium, boxShadow: tokens.shadow8, border: `1px solid ${tokens.colorNeutralStroke2}` },
  key: { display: 'inline-flex', alignItems: 'center', gap: '6px', border: 'none', background: 'none', cursor: 'pointer', padding: '2px 0', color: tokens.colorNeutralForeground2, fontFamily: 'inherit', fontSize: tokens.fontSizeBase200 },
  dot: { width: '10px', height: '10px', borderRadius: '50%' },
  side: { display: 'flex', flexDirection: 'column', gap: tokens.spacingVerticalL, minWidth: 0 },
  edgeBtn: { display: 'flex', width: '100%', textAlign: 'left', gap: '6px', alignItems: 'baseline', padding: '6px 8px', background: 'none', border: 'none', borderRadius: tokens.borderRadiusMedium, cursor: 'pointer', color: tokens.colorNeutralForeground1, fontFamily: 'inherit', fontSize: tokens.fontSizeBase200, ':hover': { backgroundColor: tokens.colorNeutralBackground1Hover } },
  edgeList: { maxHeight: '260px', overflow: 'auto', margin: '0 -8px' },
  muted: { color: tokens.colorNeutralForeground3 },
  filters: { display: 'flex', gap: tokens.spacingHorizontalL, flexWrap: 'wrap', alignItems: 'end' },
});

function hasWebGL() { try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2') || c.getContext('webgl')); } catch { return false; } }

interface FNode extends GNode { x?: number; y?: number; z?: number }
interface FLink { id: string; source: string | FNode; target: string | FNode; relation: string }
const idOf = (v: string | FNode) => (typeof v === 'string' ? v : v.id);

export default function GraphView() {
  const c = useStyles();
  const { tenant, dark } = useStore();
  const { data, error, loading, reload } = useAsync(() => api.graph(tenant, 320), [tenant]);
  const [mode, setMode] = useState<'3d' | '2d'>(hasWebGL() ? '3d' : '2d');
  const [search, setSearch] = useState('');
  const [selId, setSel] = useState<string>();
  const [hops, setHops] = useState(2);
  const [limitHops, setLimit] = useState(false);
  const [hiddenTypes, setHidden] = useState<Set<string>>(new Set());
  const box = useRef<HTMLDivElement>(null);
  const fg = useRef<{ zoomToFit?: (ms?: number, pad?: number) => void; cameraPosition?: (...a: unknown[]) => void } | null>(null);
  const [size, setSize] = useState({ w: 800, h: 560 });
  const webgl = useMemo(hasWebGL, []);

  useEffect(() => {
    if (!box.current) return;
    const ro = new ResizeObserver(([e]) => setSize({ w: Math.floor(e.contentRect.width), h: Math.floor(e.contentRect.height) }));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);
  useEffect(() => { setSel(undefined); }, [tenant]);

  const colors = useMemo(() => {
    const m: Record<string, string> = {};
    ENTITY_TYPES.forEach((t) => (m[t] = resolveToken(ENTITY_TOKENS[t])));
    m._dim = resolveToken(tokens.colorNeutralStroke2); m._link = resolveToken(tokens.colorNeutralStroke1);
    m._fg = resolveToken(tokens.colorNeutralForeground1); m._bg = resolveToken(tokens.colorNeutralBackground1); m._sel = resolveToken(tokens.colorBrandForeground1);
    return m;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [dark]);

  const adj = useMemo(() => {
    const m = new Map<string, Set<string>>();
    data?.edges.forEach((e) => { (m.get(e.head) ?? m.set(e.head, new Set()).get(e.head)!).add(e.tail); (m.get(e.tail) ?? m.set(e.tail, new Set()).get(e.tail)!).add(e.head); });
    return m;
  }, [data]);

  const visibleIds = useMemo(() => {
    if (!data) return new Set<string>();
    let ids = new Set(data.nodes.filter((n) => !hiddenTypes.has(n.type)).map((n) => n.id));
    if (limitHops && selId) {
      const dist = new Map([[selId, 0]]); const q = [selId];
      while (q.length) { const u = q.shift()!; if (dist.get(u)! >= hops) continue; adj.get(u)?.forEach((v) => { if (!dist.has(v)) { dist.set(v, dist.get(u)! + 1); q.push(v); } }); }
      ids = new Set([...ids].filter((i) => dist.has(i)));
    }
    return ids;
  }, [data, hiddenTypes, limitHops, selId, hops, adj]);

  const graphData = useMemo(() => ({
    nodes: (data?.nodes ?? []).filter((n) => visibleIds.has(n.id)).map((n) => ({ ...n })) as FNode[],
    links: (data?.edges ?? []).filter((e) => visibleIds.has(e.head) && visibleIds.has(e.tail)).map((e) => ({ id: e.id, source: e.head, target: e.tail, relation: e.relation })) as FLink[],
  }), [data, visibleIds]);

  const q = search.trim().toLowerCase();
  const matches = useMemo(() => new Set(q ? graphData.nodes.filter((n) => n.name.toLowerCase().includes(q) || n.id.toLowerCase().includes(q)).map((n) => n.id) : []), [q, graphData]);
  const neigh = useMemo(() => (selId ? adj.get(selId) ?? new Set<string>() : new Set<string>()), [selId, adj]);
  const focus = (id: string) => !selId && !q ? true : id === selId || neigh.has(id) || matches.has(id);
  const nodeColor = (n: object) => { const f = n as FNode; return focus(f.id) ? colors[f.type] ?? colors._link : colors._dim; };
  const linkColor = (l: object) => { const k = l as FLink; const a = idOf(k.source), b = idOf(k.target); return selId && (a === selId || b === selId) ? colors._sel : colors._link; };
  const sel = data?.nodes.find((n) => n.id === selId);
  const selEdges = data?.edges.filter((e) => e.head === selId || e.tail === selId) ?? [];
  const nameOf = (id: string) => data?.nodes.find((n) => n.id === id)?.name ?? id;
  const typeCounts = useMemo(() => { const m: Record<string, number> = {}; data?.nodes.forEach((n) => (m[n.type] = (m[n.type] ?? 0) + 1)); return m; }, [data]);
  const jump = (id: string) => {
    setSel(id);
    if (mode === '3d') {
      const n = graphData.nodes.find((x) => x.id === id);
      if (n && n.x != null) { const d = 120; const r = 1 + d / Math.hypot(n.x, n.y ?? 0, n.z ?? 0) || 1; fg.current?.cameraPosition?.({ x: n.x * r, y: (n.y ?? 0) * r, z: (n.z ?? 0) * r }, n, 900); }
    }
  };
  const first = [...matches][0];

  return (
    <Page
      title="Knowledge Graph Explorer"
      subtitle={data ? `${graphData.nodes.length} of ${data.nodes.length} entities, ${graphData.links.length} relations shown for ${TENANTS.find((t) => t.id === tenant)?.label}` : 'Entities and relations indexed for the tenant.'}
      commands={<>
        <ToggleButton appearance="transparent" checked={mode === '3d'} disabled={!webgl} icon={<Cube20Regular />} onClick={() => setMode('3d')}>3D</ToggleButton>
        <ToggleButton appearance="transparent" checked={mode === '2d'} icon={<Square20Regular />} onClick={() => setMode('2d')}>2D</ToggleButton>
        <Button appearance="transparent" icon={<ZoomFitRegular />} onClick={() => fg.current?.zoomToFit?.(600, 40)}>Fit to view</Button>
        <Button appearance="transparent" icon={<ArrowClockwiseRegular />} onClick={reload}>Refresh</Button>
      </>}
    >
      <div className={c.filters}>
        <Field label="Tenant"><Dropdown value={TENANTS.find((t) => t.id === tenant)?.label} selectedOptions={[tenant]} onOptionSelect={(_, d) => setStore({ tenant: d.optionValue as Tenant })} style={{ minWidth: 240 }}>{TENANTS.map((t) => <Option key={t.id} value={t.id} text={t.label}>{t.label}</Option>)}</Dropdown></Field>
        <Field label="Find entity"><Input contentBefore={<SearchRegular />} value={search} onChange={(_, d) => setSearch(d.value)} placeholder="warfarin, PA-BIO, eGFR" onKeyDown={(e) => e.key === 'Enter' && first && jump(first)} style={{ minWidth: 240 }} contentAfter={q ? <Caption1>{matches.size}</Caption1> : undefined} /></Field>
        <Field label={`Hop radius: ${hops}`} hint={selId ? undefined : 'Select a node first'} style={{ minWidth: 200 }}>
          <Slider min={1} max={4} step={1} value={hops} onChange={(_, d) => setHops(d.value)} disabled={!selId} aria-label="Hop radius" />
        </Field>
        <Switch checked={limitHops} disabled={!selId} onChange={(_, d) => setLimit(d.checked)} label="Show only within radius" />
      </div>
      {!webgl && <MessageBar layout="multiline" intent="info"><MessageBarBody><MessageBarTitle>WebGL unavailable</MessageBarTitle>Showing the 2D renderer.</MessageBarBody></MessageBar>}
      {error && <ErrorBar error={error} onRetry={reload} what="graph" />}
      <div className={c.layout}>
        <div className={c.stage} ref={box} role="application" aria-label="Interactive knowledge graph. Use the entity search and inspector for keyboard access.">
          {loading && <div style={{ padding: 24 }}><Loading label="Loading graph" /></div>}
          {data && size.w > 0 && (mode === '3d' ? (
            <ForceGraph3D
              ref={fg as never} width={size.w} height={size.h} graphData={graphData} backgroundColor={colors._bg}
              nodeColor={nodeColor} nodeLabel={(n: object) => `${(n as FNode).name} (${(n as FNode).type})`} nodeRelSize={4} nodeResolution={10}
              nodeVal={(n: object) => 1 + Math.sqrt((n as FNode).degree ?? 1)} linkColor={linkColor} linkOpacity={0.55}
              linkWidth={(l: object) => (selId && (idOf((l as FLink).source) === selId || idOf((l as FLink).target) === selId) ? 1.6 : 0.4)}
              linkDirectionalParticles={(l: object) => (selId && (idOf((l as FLink).source) === selId || idOf((l as FLink).target) === selId) ? 2 : 0)}
              linkLabel={(l: object) => (l as FLink).relation.replace(/_/g, ' ')} cooldownTicks={140} warmupTicks={30}
              showNavInfo={false} onNodeClick={(n: object) => jump((n as FNode).id)} onBackgroundClick={() => setSel(undefined)}
              onEngineStop={() => { if (!selId) fg.current?.zoomToFit?.(400, 60); }}
            />
          ) : (
            <ForceGraph2D
              ref={fg as never} width={size.w} height={size.h} graphData={graphData} backgroundColor={colors._bg}
              nodeColor={nodeColor} nodeLabel={(n: object) => `${(n as FNode).name} (${(n as FNode).type})`} nodeRelSize={4}
              nodeVal={(n: object) => 1 + Math.sqrt((n as FNode).degree ?? 1)} linkColor={linkColor} linkWidth={(l: object) => (selId && (idOf((l as FLink).source) === selId || idOf((l as FLink).target) === selId) ? 2 : 0.6)}
              linkLabel={(l: object) => (l as FLink).relation.replace(/_/g, ' ')} cooldownTicks={140}
              nodeCanvasObjectMode={() => 'after'}
              nodeCanvasObject={(n: object, ctx: CanvasRenderingContext2D, scale: number) => {
                const f = n as FNode; if (f.id !== selId && !matches.has(f.id) && scale < 2.2) return;
                ctx.font = `${12 / scale}px sans-serif`; ctx.fillStyle = colors._fg; ctx.textAlign = 'center'; ctx.fillText(f.name, f.x ?? 0, (f.y ?? 0) + 9 / scale + 4);
              }}
              onNodeClick={(n: object) => jump((n as FNode).id)} onBackgroundClick={() => setSel(undefined)}
              onEngineStop={() => { if (!selId) fg.current?.zoomToFit?.(400, 50); }}
            />
          ))}
          {data && graphData.nodes.length === 0 && <div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center' }}><Text className={c.muted}>No entities match the current filters.</Text></div>}
          <div className={c.overlay} role="group" aria-label="Legend. Click a type to show or hide it.">
            {ENTITY_TYPES.filter((t) => typeCounts[t]).map((t) => (
              <button key={t} className={c.key} aria-pressed={!hiddenTypes.has(t)} onClick={() => setHidden((h) => { const n = new Set(h); n.has(t) ? n.delete(t) : n.add(t); return n; })} style={{ opacity: hiddenTypes.has(t) ? 0.45 : 1 }}>
                <span className={c.dot} style={{ background: colors[t] }} />{t} <span className="hgr-num">{typeCounts[t]}</span>
              </button>
            ))}
          </div>
        </div>
        <div className={c.side}>
          <Card title="Inspector" bodyClass="hgr-scroll">
            {!sel ? (
              <div style={{ display: 'grid', gap: 8 }}>
                <CursorRegular fontSize={28} className={c.muted} aria-hidden />
                <Body1Strong>Select an entity</Body1Strong>
                <Caption1 className={c.muted}>Click a node, or search by name and press Enter. Its relations and hop neighbourhood appear here.</Caption1>
                {matches.size > 0 && <div>{[...matches].slice(0, 8).map((id) => <button key={id} className={c.edgeBtn} onClick={() => jump(id)}>{nameOf(id)}</button>)}</div>}
              </div>
            ) : (
              <div style={{ display: 'grid', gap: tokens.spacingVerticalS }}>
                <Subtitle2>{sel.name}</Subtitle2>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  <Badge appearance="tint" style={{ color: colors[sel.type] }}>{sel.type}</Badge><Badge appearance="outline">{selEdges.length} relations</Badge><Caption1 className={c.muted}>{sel.id}</Caption1>
                </div>
                <Divider />
                <div className={`${c.edgeList} hgr-scroll`}>
                  {selEdges.map((e: GEdge) => { const out = e.head === sel.id; const other = out ? e.tail : e.head; return (
                    <button key={e.id} className={c.edgeBtn} onClick={() => jump(other)}>
                      <span className={c.muted}>{out ? '→' : '←'}</span><span><b>{e.relation.replace(/_/g, ' ')}</b> {nameOf(other)}</span>
                    </button>); })}
                </div>
                <Button size="small" appearance="subtle" onClick={() => setSel(undefined)}>Clear selection</Button>
              </div>
            )}
          </Card>
          <Tooltip content="Graph is rendered with WebGL (three.js). Use 2D for low-power devices." relationship="description"><Caption1 className={c.muted}>Drag to orbit, scroll to zoom, click to inspect.</Caption1></Tooltip>
        </div>
      </div>
    </Page>
  );
}
