import { useMemo } from 'react';
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { shorthands, Badge, Button, Caption1, makeStyles, MessageBar, MessageBarBody, mergeClasses, tokens, Text } from '@fluentui/react-components';
import {
  ArrowClockwiseRegular, BotRegular, BranchForkRegular, DatabaseRegular, DocumentCheckmarkRegular, FlashRegular, ShieldCheckmarkRegular, SparkleRegular, ChatBubblesQuestionRegular,
} from '@fluentui/react-icons';
import { api } from '../api';
import { useAsync } from '../hooks';
import { useStore } from '../store';
import type { Dag, DagNode } from '../types';
import { ErrorBar, Loading, Page } from '../components/common';

const useStyles = makeStyles({
  canvas: { flex: 1, minHeight: '460px', borderRadius: tokens.borderRadiusLarge, overflow: 'hidden', border: `1px solid ${tokens.colorNeutralStroke3}`, boxShadow: tokens.shadow2, backgroundColor: tokens.colorNeutralBackground1 },
  node: { width: '212px', padding: `${tokens.spacingVerticalS} ${tokens.spacingHorizontalM}`, borderRadius: tokens.borderRadiusLarge, border: `1px solid ${tokens.colorNeutralStroke1}`, backgroundColor: tokens.colorNeutralBackground1, boxShadow: tokens.shadow4, display: 'flex', gap: tokens.spacingHorizontalS, alignItems: 'center' },
  agent: { backgroundColor: tokens.colorNeutralBackground3, ...shorthands.borderStyle('dashed') },
  on: { ...shorthands.borderColor(tokens.colorBrandStroke1), boxShadow: `0 0 0 2px ${tokens.colorBrandStroke1}, ${tokens.shadow8}` },
  dim: { opacity: 0.72 },
  ico: { fontSize: '22px', color: tokens.colorBrandForeground1, display: 'inline-flex' },
  legend: { display: 'flex', gap: tokens.spacingHorizontalL, flexWrap: 'wrap', alignItems: 'center' },
  sw: { display: 'inline-block', width: '22px', height: '0', borderTop: `2px solid ${tokens.colorBrandStroke1}`, verticalAlign: 'middle', marginRight: '6px' },
  swGrey: { borderTopColor: tokens.colorNeutralStroke1 },
});

const ICONS: Record<string, React.ReactElement> = {
  guard: <ShieldCheckmarkRegular />, cache: <FlashRegular />, retrieve: <BranchForkRegular />, llm: <SparkleRegular />, verify: <DocumentCheckmarkRegular />, agent: <BotRegular />, store: <DatabaseRegular />,
};
interface NData extends Record<string, unknown> { node: DagNode; on: boolean; dim: boolean; ms?: number }

function StageNode({ data }: NodeProps<Node<NData>>) {
  const c = useStyles();
  const { node, on, dim, ms } = data;
  return (
    <div className={mergeClasses(c.node, node.kind === 'agent' && c.agent, on && c.on, dim && c.dim)} role="group" aria-label={`${node.label}${on ? ', on last query path' : ''}`}>
      <Handle type="target" position={Position.Left} style={{ opacity: 0 }} /><Handle type="target" position={Position.Top} id="t" style={{ opacity: 0 }} />
      <span className={c.ico} aria-hidden>{ICONS[node.kind] ?? ICONS[node.id] ?? <BotRegular />}</span>
      <div style={{ display: 'grid' }}>
        <Text weight="semibold" size={300}>{node.label}</Text>
        <Caption1 style={{ color: tokens.colorNeutralForeground3 }}>{node.kind === 'agent' ? 'Agent' : node.id}</Caption1>
      </div>
      {ms != null && <Badge appearance="tint" size="small" className="hgr-num" style={{ marginLeft: 'auto' }}>{ms} ms</Badge>}
      <Handle type="source" position={Position.Right} style={{ opacity: 0 }} /><Handle type="source" position={Position.Bottom} id="b" style={{ opacity: 0 }} />
    </div>
  );
}
const nodeTypes = { stage: StageNode };

const POS: Record<string, { x: number; y: number }> = {
  guard: { x: 0, y: 40 }, cache: { x: 280, y: 40 }, retrieve: { x: 560, y: 40 }, synthesize: { x: 840, y: 40 }, verify: { x: 1120, y: 40 },
  observability: { x: 1120, y: 230 }, sre: { x: 700, y: 230 }, rca: { x: 280, y: 230 },
};

export default function DagView() {
  const c = useStyles();
  const { data, error, loading, reload } = useAsync<Dag>(() => api.dag(), []);
  const { lastQuery } = useStore();

  const { nodes, edges, path } = useMemo(() => {
    if (!data) return { nodes: [] as Node<NData>[], edges: [] as Edge[], path: new Set<string>() };
    const q = lastQuery;
    const path = new Set<string>();
    if (q) {
      path.add('guard');
      if (!q.blocked) { path.add('cache'); if (!q.cache_hit) ['retrieve', 'synthesize'].forEach((s) => path.add(s)); path.add('verify'); }
      path.add('observability');
    }
    const extra = data.nodes.filter((n) => !POS[n.id]);
    const ns: Node<NData>[] = data.nodes.map((n) => ({
      id: n.id, type: 'stage', position: POS[n.id] ?? { x: 120 + extra.indexOf(n) * 220, y: 410 },
      data: { node: n, on: path.has(n.id), dim: !!q && !path.has(n.id), ms: q && path.has(n.id) ? (q.metrics.stages as unknown as Record<string, number>)[n.id] : undefined },
    }));
    const order = ['guard', 'cache', 'retrieve', 'synthesize', 'verify', 'observability'];
    const es: Edge[] = data.edges.map((e) => {
      const hot = !!q && path.has(e.source) && path.has(e.target) && order.indexOf(e.target) > order.indexOf(e.source);
      return {
        id: `${e.source}-${e.target}`, source: e.source, target: e.target, label: e.label, type: 'smoothstep',
        animated: false, className: 'hgr-anim',
        style: { stroke: hot ? 'var(--colorBrandStroke1)' : 'var(--colorNeutralStroke1)', strokeWidth: hot ? 2.5 : 1.5, opacity: q && !hot ? 0.45 : 1 },
        markerEnd: { type: MarkerType.ArrowClosed, color: hot ? 'var(--colorBrandStroke1)' : 'var(--colorNeutralStroke1)' },
        labelStyle: { fontSize: 11, fill: 'var(--colorNeutralForeground2)' }, labelBgStyle: { fill: 'var(--colorNeutralBackground1)' }, labelBgPadding: [4, 2] as [number, number],
      };
    });
    return { nodes: ns, edges: es, path };
  }, [data, lastQuery]);

  return (
    <Page
      title="LangGraph DAG Visualizer"
      subtitle="Query-path topology with the SRE and RCA control loop. Animated edges show data flow."
      commands={<Button appearance="transparent" icon={<ArrowClockwiseRegular />} onClick={reload}>Reload topology</Button>}
    >
      {error && <ErrorBar error={error} onRetry={reload} what="DAG" />}
      {lastQuery ? (
        <MessageBar layout="multiline" intent="info"><MessageBarBody>Highlighting the path of your last query: {[...path].join(' → ')}{lastQuery.blocked ? ' (blocked at guard)' : lastQuery.cache_hit ? ' (cache hit skipped retrieval and synthesis)' : ''}.</MessageBarBody></MessageBar>
      ) : (
        <MessageBar layout="multiline" icon={<ChatBubblesQuestionRegular />}><MessageBarBody>Run a query in the Query Console to highlight its path and per-stage timings here.</MessageBarBody></MessageBar>
      )}
      <div className={c.legend}>
        <Caption1><span className={c.sw} />Last query path</Caption1><Caption1><span className={mergeClasses(c.sw, c.swGrey)} />Available route</Caption1><Caption1>Dashed node: agent (SRE alone mutates live state; RCA only proposes)</Caption1>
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
