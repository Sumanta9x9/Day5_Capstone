import { useMemo, useState } from 'react';
import { makeStyles, tokens, Caption1 } from '@fluentui/react-components';
import type { Subgraph } from '../types';
import { ENTITY_TOKENS } from '../theme';

const useStyles = makeStyles({
  svg: { width: '100%', height: 'auto', display: 'block' },
  label: { fontSize: '11px', fill: tokens.colorNeutralForeground1, fontFamily: 'inherit', paintOrder: 'stroke', stroke: tokens.colorNeutralBackground1, strokeWidth: '3px' },
  legend: { display: 'flex', flexWrap: 'wrap', gap: '4px 12px', marginTop: tokens.spacingVerticalS },
  key: { display: 'inline-flex', alignItems: 'center', gap: '6px', color: tokens.colorNeutralForeground2 },
  dot: { width: '10px', height: '10px', borderRadius: '50%', display: 'inline-block' },
});

/** Compact radial evidence graph. Type-grouped angular layout, cited edges emphasised. */
export function MiniGraph({ graph, cited }: { graph: Subgraph; cited: Set<string> }) {
  const c = useStyles();
  const [hover, setHover] = useState<string>();
  const W = 420, H = 320;
  const pos = useMemo(() => {
    const sorted = [...graph.nodes].sort((a, b) => a.type.localeCompare(b.type) || a.name.localeCompare(b.name));
    const deg = new Map<string, number>();
    graph.edges.forEach((e) => { deg.set(e.head, (deg.get(e.head) ?? 0) + 1); deg.set(e.tail, (deg.get(e.tail) ?? 0) + 1); });
    const hub = [...sorted].sort((a, b) => (deg.get(b.id) ?? 0) - (deg.get(a.id) ?? 0))[0];
    const rest = sorted.filter((n) => n !== hub);
    const m = new Map<string, { x: number; y: number }>();
    if (hub) m.set(hub.id, { x: W / 2, y: H / 2 });
    rest.forEach((n, i) => {
      const a = (i / rest.length) * Math.PI * 2 - Math.PI / 2;
      m.set(n.id, { x: W / 2 + Math.cos(a) * 160, y: H / 2 + Math.sin(a) * 118 });
    });
    return m;
  }, [graph]);
  const types = [...new Set(graph.nodes.map((n) => n.type))];
  const nodeIds = new Set(graph.nodes.map((n) => n.id));
  const edges = graph.edges.filter((e) => nodeIds.has(e.head) && nodeIds.has(e.tail));
  const he = edges.find((e) => e.id === hover);
  return (
    <div>
      <svg className={c.svg} viewBox={`-80 0 ${W + 160} ${H}`} role="img" aria-label={`Evidence subgraph with ${graph.nodes.length} entities and ${edges.length} relations`}>
        {edges.map((e) => {
          const a = pos.get(e.head)!, b = pos.get(e.tail)!;
          const on = cited.has(e.id) || hover === e.id;
          return (
            <g key={e.id} onMouseEnter={() => setHover(e.id)} onMouseLeave={() => setHover(undefined)}>
              <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={on ? tokens.colorBrandStroke1 : tokens.colorNeutralStroke1} strokeWidth={on ? 2.5 : 1.25} strokeOpacity={on ? 1 : 0.7} />
              <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="transparent" strokeWidth={12}><title>{`${e.id}: ${e.relation.replace(/_/g, ' ')}`}</title></line>
            </g>
          );
        })}
        {graph.nodes.map((n) => {
          const p = pos.get(n.id)!;
          const right = p.x >= W / 2;
          return (
            <g key={n.id}>
              <circle cx={p.x} cy={p.y} r={9} fill={ENTITY_TOKENS[n.type] ?? tokens.colorNeutralForeground3} stroke={tokens.colorNeutralBackground1} strokeWidth={2}><title>{`${n.name} (${n.type})`}</title></circle>
              <text className={c.label} x={p.x + (Math.abs(p.x - W / 2) < 8 ? 0 : right ? 14 : -14)} y={p.y + (Math.abs(p.x - W / 2) < 8 ? 24 : 4)} textAnchor={Math.abs(p.x - W / 2) < 8 ? 'middle' : right ? 'start' : 'end'}>
                {n.name.length > 22 ? `${n.name.slice(0, 21)}…` : n.name}
              </text>
            </g>
          );
        })}
      </svg>
      <Caption1 role="status" style={{ minHeight: 18, display: 'block', color: tokens.colorNeutralForeground3 }}>
        {he ? `${he.id}: ${graph.nodes.find((n) => n.id === he.head)?.name} ${he.relation.replace(/_/g, ' ')} ${graph.nodes.find((n) => n.id === he.tail)?.name}` : 'Highlighted edges are cited in the answer.'}
      </Caption1>
      <div className={c.legend}>{types.map((t) => <Caption1 key={t} className={c.key}><span className={c.dot} style={{ background: ENTITY_TOKENS[t] }} />{t}</Caption1>)}</div>
    </div>
  );
}
