import { useMemo } from 'react';
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { shorthands, Badge, Button, Caption1, makeStyles, MessageBar, MessageBarBody, mergeClasses, tokens, Text } from '@fluentui/react-components';
import {
  ArrowClockwiseRegular, BotRegular, BranchForkRegular, DatabaseRegular, DocumentCheckmarkRegular, FlashRegular, ShieldCheckmarkRegular, SparkleRegular, ChatBubblesQuestionRegular, PersonRegular, WrenchRegular, CircleSmallRegular,
} from '@fluentui/react-icons';
import { api } from '../api';
import { useAsync } from '../hooks';
import { useStore } from '../store';
import type { Dag, DagNode } from '../types';
import { ErrorBar, Loading, Page } from '../components/common';

const useStyles = makeStyles({
  canvas: { flex: 'none', height: 'clamp(380px, 56vh, 600px)', borderRadius: tokens.borderRadiusLarge, overflow: 'hidden', border: `1px solid ${tokens.colorNeutralStroke3}`, boxShadow: tokens.shadow2, backgroundColor: tokens.colorNeutralBackground1 },
  node: { width: '200px', padding: `${tokens.spacingVerticalS} ${tokens.spacingHorizontalM}`, borderRadius: tokens.borderRadiusLarge, border: `1px solid ${tokens.colorNeutralStroke1}`, backgroundColor: tokens.colorNeutralBackground1, boxShadow: tokens.shadow4, display: 'flex', gap: tokens.spacingHorizontalS, alignItems: 'center' },
  agent: { backgroundColor: tokens.colorNeutralBackground3, ...shorthands.borderStyle('dashed') },
  on: { ...shorthands.borderColor(tokens.colorBrandStroke1), boxShadow: `0 0 0 2px ${tokens.colorBrandStroke1}, ${tokens.shadow8}` },
  dim: { opacity: 0.72 },
  human: { ...shorthands.borderColor(tokens.colorStatusWarningBorder1), borderLeftWidth: '5px', backgroundColor: tokens.colorStatusWarningBackground1 },
  lane: { fontSize: tokens.fontSizeBase200, fontWeight: tokens.fontWeightSemibold, color: tokens.colorNeutralForeground3, whiteSpace: 'nowrap', pointerEvents: 'none' },
  ico: { fontSize: '22px', color: tokens.colorBrandForeground1, display: 'inline-flex' },
  legend: { display: 'flex', gap: tokens.spacingHorizontalL, flexWrap: 'wrap', alignItems: 'center' },
  sw: { display: 'inline-block', width: '22px', height: '0', borderTop: `2px solid ${tokens.colorBrandStroke1}`, verticalAlign: 'middle', marginRight: '6px' },
  swGrey: { borderTopColor: tokens.colorNeutralStroke1 },
  swDash: { borderTopStyle: 'dashed' },
});

const ICONS: Record<string, React.ReactElement> = {
  guard: <ShieldCheckmarkRegular />, cache: <FlashRegular />, retrieve: <BranchForkRegular />, llm: <SparkleRegular />, verify: <DocumentCheckmarkRegular />, agent: <BotRegular />, store: <DatabaseRegular />, human: <PersonRegular />, tool: <WrenchRegular />, node: <CircleSmallRegular />,
};
interface NData extends Record<string, unknown> { node: DagNode; text?: string; on: boolean; dim: boolean; ms?: number }

function StageNode({ data }: NodeProps<Node<NData>>) {
  const c = useStyles();
  const { node, on, dim, ms } = data;
  return (
    <div className={mergeClasses(c.node, node.kind === 'agent' && c.agent, node.kind === 'human' && c.human, on && c.on, dim && c.dim)} role="group" aria-label={`${node.label}${on ? ', on last query path' : ''}`}>
      <Handle type="target" position={Position.Left} style={{ opacity: 0 }} /><Handle type="target" position={Position.Top} id="t" style={{ opacity: 0 }} />
      <span className={c.ico} aria-hidden>{ICONS[node.kind] ?? ICONS[node.id] ?? <BotRegular />}</span>
      <div style={{ display: 'grid' }}>
        <Text weight="semibold" size={300}>{node.label}</Text>
        <Caption1 style={{ color: tokens.colorNeutralForeground3 }}>{node.kind === 'agent' ? `Agent · ${node.id}` : node.kind === 'human' ? 'Human interrupt' : node.id}</Caption1>
      </div>
      {ms != null && <Badge appearance="tint" size="small" className="hgr-num" style={{ marginLeft: 'auto' }}>{ms} ms</Badge>}
      <Handle type="source" position={Position.Right} style={{ opacity: 0 }} /><Handle type="source" position={Position.Bottom} id="b" style={{ opacity: 0 }} />
    </div>
  );
}
function LaneLabel({ data }: NodeProps<Node<NData>>) { const c = useStyles(); return <div className={c.lane}>{data.text}</div>; }
const nodeTypes = { stage: StageNode, lane: LaneLabel };

const COL = 240, ROW = 92, LANE_GAP = 70, WRAP = 5;

/** Longest-path layering per graph. Back edges (retry loops) are dropped from the layering via DFS so cycles do not diverge. */
function layout(dag: Dag) {
  const lane = (n: DagNode) => (n.graph === 'query' ? 0 : 1);
  const byId = new Map(dag.nodes.map((n) => [n.id, n]));
  const fwd = dag.edges.filter((e) => !e.cross_graph && byId.has(e.source) && byId.has(e.target) && lane(byId.get(e.source)!) === lane(byId.get(e.target)!) && !(byId.get(e.source)!.kind === 'store' && byId.get(e.target)!.kind === 'agent')); // store lookups are side reads, not flow
  const adj = new Map<string, string[]>();
  fwd.forEach((e) => adj.set(e.source, [...(adj.get(e.source) ?? []), e.target]));
  const state = new Map<string, 1 | 2>(); const back = new Set<string>();
  const dfs = (u: string) => { state.set(u, 1); for (const v of adj.get(u) ?? []) { if (state.get(v) === 1) back.add(`${u}>${v}`); else if (!state.has(v)) dfs(v); } state.set(u, 2); };
  const hasIn = new Set(fwd.map((e) => e.target));
  dag.nodes.filter((n) => !hasIn.has(n.id)).forEach((n) => !state.has(n.id) && dfs(n.id));
  dag.nodes.forEach((n) => !state.has(n.id) && dfs(n.id));
  const dagEdges = fwd.filter((e) => !back.has(`${e.source}>${e.target}`));
  const layer = new Map<string, number>(dag.nodes.map((n) => [n.id, 0]));
  for (let i = 0; i < dag.nodes.length; i++) dagEdges.forEach((e) => layer.set(e.target, Math.max(layer.get(e.target)!, layer.get(e.source)! + 1)));
  const pos = new Map<string, { x: number; y: number }>(); const laneH: number[] = [0, 0];
  [0, 1].forEach((l) => {
    const cols = new Map<number, DagNode[]>();
    dag.nodes.filter((n) => lane(n) === l).forEach((n) => cols.set(layer.get(n.id)!, [...(cols.get(layer.get(n.id)!) ?? []), n]));
    const tall = Math.max(1, ...[...cols.values()].map((a) => a.length)) * ROW;
    const rows = Math.floor(Math.max(0, ...cols.keys()) / WRAP) + 1;           // wrap long lanes so the fitted view stays legible
    laneH[l] = rows * tall + (rows - 1) * 24;
    cols.forEach((a, x) => a.forEach((n, i) => pos.set(n.id, { x: (x % WRAP) * COL, y: Math.floor(x / WRAP) * (tall + 24) + (tall - a.length * ROW) / 2 + i * ROW })));
  });
  const y1 = 30 + laneH[0] + LANE_GAP;
  dag.nodes.filter((n) => lane(n) === 1).forEach((n) => { const p = pos.get(n.id)!; pos.set(n.id, { x: p.x, y: p.y + y1 }); });
  dag.nodes.filter((n) => lane(n) === 0).forEach((n) => { const p = pos.get(n.id)!; pos.set(n.id, { x: p.x, y: p.y + 30 }); });
  return { pos, laneY: [0, y1 - 30] };
}

export default function DagView() {
  const c = useStyles();
  const { data, error, loading, reload } = useAsync<Dag>(() => api.dag(), []);
  const { lastQuery } = useStore();

  const { nodes, edges, path } = useMemo(() => {
    if (!data) return { nodes: [] as Node<NData>[], edges: [] as Edge[], path: [] as string[] };
    const q = lastQuery;
    const seq: string[] = [];
    if (q) {
      seq.push('sre_gate', 'guard');
      if (q.blocked) seq.push('finalize');
      else { seq.push('cache'); if (!q.cache_hit) seq.push('retrieve', 'synthesize', 'verify'); seq.push('scrub', 'finalize'); }
      seq.push('observe');
    }
    const ids = new Set(data.nodes.map((n) => n.id));
    const path = seq.filter((id) => ids.has(id));
    const on = new Set(path);
    const hotPairs = new Set(path.slice(1).map((id, i) => `${path[i]}>${id}`));
    const { pos, laneY } = layout(data);
    const stages = q?.metrics.stages as unknown as Record<string, number | undefined> | undefined;
    const ns: Node<NData>[] = data.nodes.map((n) => ({
      id: n.id, type: 'stage', position: pos.get(n.id) ?? { x: 0, y: 0 },
      data: { node: n, on: on.has(n.id), dim: !!q && !on.has(n.id), ms: q && on.has(n.id) && stages?.[n.id] != null ? stages[n.id] : undefined },
    }));
    const lanes: Node<NData>[] = [['Query graph', 0], ['Incident graph', 1]].map(([t, l]) => ({
      id: `lane-${l}`, type: 'lane', position: { x: -10, y: laneY[l as number] }, selectable: false, draggable: false, focusable: false,
      data: { node: { id: `lane-${l}`, label: String(t), kind: 'lane' }, text: String(t), on: false, dim: false },
    }));
    const es: Edge[] = data.edges.map((e) => {
      const hot = !!q && hotPairs.has(`${e.source}>${e.target}`);
      const cross = !!e.cross_graph;
      return {
        id: `${e.source}-${e.target}`, source: e.source, target: e.target, label: e.label, type: 'smoothstep',
        ...(cross ? { sourceHandle: 'b', targetHandle: 't' } : {}),
        animated: false, className: 'hgr-anim',
        style: { stroke: hot ? 'var(--colorBrandStroke1)' : 'var(--colorNeutralStroke1)', strokeWidth: hot ? 2.5 : 1.5, opacity: q && !hot ? 0.45 : 1, ...(cross ? { strokeDasharray: '2 5' } : e.conditional ? { strokeDasharray: '7 4' } : {}) },
        markerEnd: { type: MarkerType.ArrowClosed, color: hot ? 'var(--colorBrandStroke1)' : 'var(--colorNeutralStroke1)' },
        labelStyle: { fontSize: 11, fill: 'var(--colorNeutralForeground2)' }, labelBgStyle: { fill: 'var(--colorNeutralBackground1)' }, labelBgPadding: [4, 2] as [number, number],
      };
    });
    return { nodes: [...lanes, ...ns], edges: es, path };
  }, [data, lastQuery]);

  return (
    <Page
      title="LangGraph DAG Visualizer"
      subtitle="Read from the compiled LangGraph graphs: the query graph on top and the incident graph below. Dashed edges are conditional."
      commands={<Button appearance="transparent" icon={<ArrowClockwiseRegular />} onClick={reload}>Reload topology</Button>}
    >
      {error && <ErrorBar error={error} onRetry={reload} what="DAG" />}
      {lastQuery ? (
        <MessageBar layout="multiline" intent="info"><MessageBarBody>Highlighting the path of your last query: {path.join(' → ')}{lastQuery.blocked ? ' (blocked at guard)' : lastQuery.cache_hit ? ' (cache hit skipped retrieval and synthesis)' : ''}.</MessageBarBody></MessageBar>
      ) : (
        <MessageBar layout="multiline" icon={<ChatBubblesQuestionRegular />}><MessageBarBody>Run a query in the Query Console to highlight its path and per-stage timings here.</MessageBarBody></MessageBar>
      )}
      <div className={c.legend}>
        <Caption1><span className={c.sw} />Last query path</Caption1><Caption1><span className={mergeClasses(c.sw, c.swGrey)} />Available route</Caption1><Caption1><span className={mergeClasses(c.sw, c.swGrey, c.swDash)} />Conditional edge (labelled with its condition)</Caption1><Caption1><span className={mergeClasses(c.sw, c.swGrey)} style={{ borderTopStyle: 'dotted' }} />Cross-graph hand-off</Caption1><Caption1>Dashed node: agent (SRE alone mutates live state; RCA only proposes). Amber node: human interrupt.</Caption1>
      </div>
      <div className={c.canvas} aria-label="LangGraph topology diagram">
        {loading ? <div style={{ padding: 24 }}><Loading label="Loading DAG" /></div> : (
          <ReactFlow style={{ background: 'transparent', '--xy-controls-button-background-color-default': 'var(--colorNeutralBackground1)', '--xy-controls-button-color-default': 'var(--colorNeutralForeground1)', '--xy-controls-button-border-color-default': 'var(--colorNeutralStroke2)', '--xy-minimap-background-color-default': 'var(--colorNeutralBackground2)', '--xy-edge-label-color-default': 'var(--colorNeutralForeground2)' } as React.CSSProperties} nodes={nodes} edges={edges} nodeTypes={nodeTypes} onInit={(i) => { [80, 300, 700].forEach((t) => setTimeout(() => void i.fitView({ padding: '48px' }), t)); }} fitView fitViewOptions={{ padding: 0.15 }} nodesConnectable={false} proOptions={{ hideAttribution: true }} minZoom={0.3}>
            <Background gap={20} color="var(--colorNeutralStroke3)" /><Controls showInteractive={false} />
          </ReactFlow>
        )}
      </div>
    </Page>
  );
}
