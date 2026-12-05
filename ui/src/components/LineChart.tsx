import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { makeStyles, tokens, Caption1 } from '@fluentui/react-components';

export interface Series { name: string; color: string; values: (number | null)[]; dashed?: boolean }
const useStyles = makeStyles({
  wrap: { position: 'relative' },
  svg: { display: 'block', touchAction: 'none' },
  tick: { fontSize: '11px', fill: tokens.colorNeutralForeground3, fontVariantNumeric: 'tabular-nums' },
  lbl: { fontSize: '11px', fontWeight: 600, paintOrder: 'stroke', stroke: tokens.colorNeutralBackground1, strokeWidth: '3px' },
  tip: { position: 'absolute', pointerEvents: 'none', zIndex: 3, backgroundColor: tokens.colorNeutralBackground1, border: `1px solid ${tokens.colorNeutralStroke2}`, borderRadius: tokens.borderRadiusMedium, boxShadow: tokens.shadow8, padding: '6px 10px', fontSize: tokens.fontSizeBase200, whiteSpace: 'nowrap' },
  legend: { display: 'flex', gap: tokens.spacingHorizontalL, flexWrap: 'wrap', marginTop: tokens.spacingVerticalXS },
  key: { display: 'inline-flex', alignItems: 'center', gap: '6px', color: tokens.colorNeutralForeground2 },
});

const nice = (max: number) => { const p = 10 ** Math.floor(Math.log10(max || 1)); const m = max / p; return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p; };

/** Lightweight SVG line chart: 2px lines, recessive grid, crosshair + tooltip, optional threshold, legend + end labels. */
export function LineChart({ series, times, height = 190, fmt = (v) => String(Math.round(v)), yMax, threshold, unit = '' }: {
  series: Series[]; times: string[]; height?: number; fmt?: (v: number) => string; yMax?: number; threshold?: { value: number; label: string }; unit?: string;
}) {
  const c = useStyles();
  const id = useId();
  const ref = useRef<HTMLDivElement>(null);
  const [hi, setHi] = useState<number>();
  const [W, setW] = useState(360);
  useEffect(() => { const el = ref.current; if (!el) return; const ro = new ResizeObserver(([e]) => setW(Math.max(240, Math.floor(e.contentRect.width)))); ro.observe(el); return () => ro.disconnect(); }, []);
  const H = height, L = 40, R = 58, T = 10, B = 22;
  const n = Math.max(...series.map((s) => s.values.length), 1);
  const max = yMax ?? nice(Math.max(threshold?.value ?? 0, ...series.flatMap((s) => s.values.filter((v): v is number => v != null))) * 1.1);
  const x = (i: number) => L + (n <= 1 ? 0 : (i / (n - 1)) * (W - L - R));
  const y = (v: number) => T + (1 - v / max) * (H - T - B);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * max);
  const paths = useMemo(() => series.map((s) => {
    let d = '', pen = false;
    s.values.forEach((v, i) => { if (v == null) { pen = false; return; } d += `${pen ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`; pen = true; });
    return d;
  }), [series, n, max]); // eslint-disable-line react-hooks/exhaustive-deps
  const onMove = (e: React.PointerEvent) => {
    const r = ref.current!.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    setHi(Math.max(0, Math.min(n - 1, Math.round(((px - L) / (W - L - R)) * (n - 1)))));
  };
  const label = (t: string) => new Date(t).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  const text = series.map((s) => `${s.name} latest ${s.values.at(-1) != null ? fmt(s.values.at(-1)!) : 'n/a'}${unit}`).join('; ');
  return (
    <div className={c.wrap} ref={ref} onPointerMove={onMove} onPointerLeave={() => setHi(undefined)}>
      <svg className={c.svg} width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={text}>
        {ticks.map((t) => <g key={t}><line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke={tokens.colorNeutralStroke3} strokeWidth={1} /><text className={c.tick} x={L - 6} y={y(t) + 4} textAnchor="end">{fmt(t)}</text></g>)}
        {threshold && <g><line x1={L} x2={W - R} y1={y(threshold.value)} y2={y(threshold.value)} stroke={tokens.colorStatusDangerForeground1} strokeDasharray="4 3" strokeWidth={1.25} /><text className={c.tick} x={W - R + 4} y={y(threshold.value) + 4} fill={tokens.colorStatusDangerForeground1} style={{ fill: tokens.colorStatusDangerForeground1 }}>{threshold.label}</text></g>}
        {times.length > 1 && [0, n - 1].map((i) => <text key={i} className={c.tick} x={x(i)} y={H - 5} textAnchor={i === 0 ? 'start' : 'end'}>{times[i] ? label(times[i]) : ''}</text>)}
        {series.map((s, i) => <path key={s.name} d={paths[i]} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" strokeDasharray={s.dashed ? '5 3' : undefined} />)}
        {series.map((s) => { const last = s.values.length - 1; const v = s.values[last]; return v != null ? <g key={s.name}><circle cx={x(last)} cy={y(v)} r={3.5} fill={s.color} stroke={tokens.colorNeutralBackground1} strokeWidth={2} /><text className={c.lbl} x={x(last) + 8} y={y(v) + 4} fill={s.color} style={{ fill: tokens.colorNeutralForeground1 }}>{fmt(v)}{unit}</text></g> : null; })}
        {hi != null && <g><line x1={x(hi)} x2={x(hi)} y1={T} y2={H - B} stroke={tokens.colorNeutralStroke1} />{series.map((s) => s.values[hi] != null && <circle key={s.name} cx={x(hi)} cy={y(s.values[hi]!)} r={4} fill={s.color} stroke={tokens.colorNeutralBackground1} strokeWidth={2} />)}</g>}
        <desc id={id}>{text}</desc>
      </svg>
      {hi != null && (
        <div className={c.tip} style={{ left: `min(calc(${(x(hi) / W) * 100}% + 12px), calc(100% - 170px))`, top: 4 }}>
          <Caption1 style={{ display: 'block', color: tokens.colorNeutralForeground3 }}>{times[hi] ? label(times[hi]) : ''}</Caption1>
          {series.map((s) => <div key={s.name} className="hgr-num"><span style={{ color: s.color }}>●</span> {s.name}: <b>{s.values[hi] != null ? fmt(s.values[hi]!) : 'n/a'}{unit}</b></div>)}
        </div>
      )}
      {series.length > 1 && <div className={c.legend}>{series.map((s) => <Caption1 key={s.name} className={c.key}><svg width="18" height="8" aria-hidden><line x1="0" x2="18" y1="4" y2="4" stroke={s.color} strokeWidth="2" strokeDasharray={s.dashed ? '5 3' : undefined} /></svg>{s.name}</Caption1>)}</div>}
    </div>
  );
}
