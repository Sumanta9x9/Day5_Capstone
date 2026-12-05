import { makeStyles, tokens, Caption1, Body1Strong, mergeClasses } from '@fluentui/react-components';
import type { Stages } from '../types';

const STAGES: (keyof Stages)[] = ['sre_gate', 'guard', 'cache', 'mcp', 'retrieve', 'synthesize', 'verify'];
export const STAGE_COLORS: Record<string, string> = {
  guard: tokens.colorPalettePurpleBorderActive, cache: tokens.colorPaletteTealBorderActive, retrieve: tokens.colorPaletteBlueBorderActive,
  sre_gate: tokens.colorPaletteBerryBorderActive, mcp: tokens.colorPaletteForestBorderActive, synthesize: tokens.colorBrandBackground, verify: tokens.colorPaletteMarigoldBorderActive,
};
const useStyles = makeStyles({
  bar: { display: 'flex', height: '14px', gap: '2px', borderRadius: tokens.borderRadiusMedium, overflow: 'hidden' },
  seg: { minWidth: '2px', transitionProperty: 'flex-grow', transitionDuration: tokens.durationSlow },
  legend: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: tokens.spacingVerticalXS, marginTop: tokens.spacingVerticalM },
  key: { display: 'flex', alignItems: 'center', gap: '6px', color: tokens.colorNeutralForeground2 },
  dot: { width: '10px', height: '10px', borderRadius: '2px', flexShrink: 0 },
  total: { display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: tokens.spacingVerticalS },
  num: { fontVariantNumeric: 'tabular-nums', marginLeft: 'auto', color: tokens.colorNeutralForeground1 },
});

export function LatencyBar({ stages, total }: { stages: Stages; total: number }) {
  const c = useStyles();
  const used = STAGES.filter((s) => (stages[s] ?? 0) > 0);
  const listed = STAGES.filter((s) => stages[s] != null);
  return (
    <div>
      <div className={c.total}><Caption1>Stage latency</Caption1><Body1Strong className="hgr-num">{total.toLocaleString()} ms</Body1Strong></div>
      <div className={c.bar} role="img" aria-label={`Latency by stage: ${used.map((s) => `${s} ${stages[s]} ms`).join(', ')}`}>
        {used.map((s) => <div key={s} className={mergeClasses(c.seg)} style={{ flexGrow: stages[s], background: STAGE_COLORS[s] }} title={`${s}: ${stages[s]} ms`} />)}
      </div>
      <div className={c.legend}>
        {listed.map((s) => (
          <Caption1 key={s} className={c.key}><span className={c.dot} style={{ background: STAGE_COLORS[s] }} />{s}<span className={c.num}>{stages[s] ?? 0} ms</span></Caption1>
        ))}
      </div>
    </div>
  );
}
