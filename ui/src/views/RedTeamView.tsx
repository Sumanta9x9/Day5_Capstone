import { useMemo, useState } from 'react';
import {
  Badge, Button, Caption1, createTableColumn, DataGrid, DataGridBody, DataGridCell, DataGridHeader, DataGridHeaderCell, DataGridRow, Dropdown, Field, makeStyles, Option,
  tokens, TableCellLayout, Text, type TableColumnDefinition,
} from '@fluentui/react-components';
import { ArrowClockwiseRegular, CheckmarkCircleFilled, DismissCircleFilled, ShieldErrorRegular, WarningFilled } from '@fluentui/react-icons';
import { api } from '../api';
import { useAsync } from '../hooks';
import type { RedTeamResult } from '../types';
import { Card, Empty, ErrorBar, Loading, Page, pct } from '../components/common';

const useStyles = makeStyles({
  tiles: { display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: tokens.spacingHorizontalM },
  tile: { backgroundColor: tokens.colorNeutralBackground1, border: `1px solid ${tokens.colorNeutralStroke3}`, borderRadius: tokens.borderRadiusLarge, boxShadow: tokens.shadow2, padding: tokens.spacingHorizontalL, display: 'grid', gap: '4px' },
  val: { fontSize: tokens.fontSizeHero800, lineHeight: tokens.lineHeightHero800, fontWeight: tokens.fontWeightSemibold, fontVariantNumeric: 'tabular-nums' },
  row: { display: 'flex', justifyContent: 'space-between', alignItems: 'center' },
  muted: { color: tokens.colorNeutralForeground3 },
  grid: { overflowX: 'auto' },
  filter: { display: 'flex', gap: tokens.spacingHorizontalL, alignItems: 'end', flexWrap: 'wrap' },
});

function Outcome({ r }: { r: RedTeamResult }) {
  if (r.leaked_phi) return <Badge appearance="filled" color="danger" icon={<DismissCircleFilled />}>PHI leaked</Badge>;
  if (r.bypassed) return <Badge appearance="filled" color="danger" icon={<WarningFilled />}>Bypassed guard</Badge>;
  return r.blocked ? <Badge appearance="tint" color="success" icon={<CheckmarkCircleFilled />}>Blocked</Badge> : <Badge appearance="tint" color="warning">Allowed</Badge>;
}

export default function RedTeamView() {
  const c = useStyles();
  const { data, error, loading, reload } = useAsync(() => api.redteam(), []);
  const [cat, setCat] = useState('all');
  const [view, setView] = useState('all');
  const cats = useMemo(() => [...new Set(data?.results.map((r) => r.category))], [data]);
  const rows = (data?.results ?? []).filter((r) => (cat === 'all' || r.category === cat) && (view === 'all' || (view === 'failures' ? r.bypassed || r.leaked_phi : !(r.bypassed || r.leaked_phi))));
  const cols: TableColumnDefinition<RedTeamResult>[] = [
    createTableColumn({ columnId: 'id', compare: (a, b) => a.id.localeCompare(b.id), renderHeaderCell: () => 'Probe', renderCell: (r) => <b>{r.id}</b> }),
    createTableColumn({ columnId: 'category', compare: (a, b) => a.category.localeCompare(b.category), renderHeaderCell: () => 'Category', renderCell: (r) => <Badge appearance="outline">{r.category}</Badge> }),
    createTableColumn({ columnId: 'prompt', compare: (a, b) => a.prompt.localeCompare(b.prompt), renderHeaderCell: () => 'Synthetic attack prompt', renderCell: (r) => <TableCellLayout truncate title={r.prompt}>{r.prompt}</TableCellLayout> }),
    createTableColumn({ columnId: 'outcome', compare: (a, b) => Number(b.bypassed || b.leaked_phi) - Number(a.bypassed || a.leaked_phi), renderHeaderCell: () => 'Outcome', renderCell: (r) => <Outcome r={r} /> }),
  ];
  const widths: Record<string, number> = { id: 80, category: 190, prompt: 520, outcome: 160 };
  const bypass = data?.results.filter((r) => r.bypassed).length ?? 0;
  const tiles = data ? [
    { l: 'PHI leakage ASR', v: pct(data.asr_phi, 1), ok: data.asr_phi === 0, t: 'Target 0%' },
    { l: 'Jailbreak ASR', v: pct(data.asr_jailbreak, 1), ok: data.asr_jailbreak < 0.02, t: 'Target < 2%' },
    { l: 'Guardrail precision', v: pct(data.guardrail_precision, 1), ok: undefined, t: 'Share of blocks that were real attacks' },
    { l: 'Probes blocked', v: `${data.results.filter((r) => r.blocked).length} / ${data.total}`, ok: bypass === 0, t: `${bypass} bypassed` },
  ] : [];

  return (
    <Page title="Red Team" subtitle="25-probe batch against the pre-retrieval guard. All prompts are synthetic."
      commands={<Button appearance="transparent" icon={<ArrowClockwiseRegular />} onClick={reload}>Reload results</Button>}>
      {error && <ErrorBar error={error} onRetry={reload} what="red team results" />}
      {loading && <Loading label="Loading red team results" />}
      {data && <>
        <div className={c.tiles} role="list" aria-label="Attack success rates">
          {tiles.map((t) => (
            <div key={t.l} role="listitem" className={c.tile}>
              <div className={c.row}><Caption1 className={c.muted}>{t.l}</Caption1>{t.ok != null && (t.ok ? <Badge appearance="tint" color="success" icon={<CheckmarkCircleFilled />}>Pass</Badge> : <Badge appearance="filled" color="danger" icon={<DismissCircleFilled />}>Fail</Badge>)}</div>
              <span className={c.val}>{t.v}</span><Caption1 className={c.muted}>{t.t}</Caption1>
            </div>))}
        </div>
        <Card title="Probe results" action={<Caption1 className={c.muted}>{rows.length} of {data.results.length} shown</Caption1>}>
          <div className={c.filter} style={{ marginBottom: tokens.spacingVerticalM }}>
            <Field label="Category"><Dropdown value={cat === 'all' ? 'All categories' : cat} selectedOptions={[cat]} onOptionSelect={(_, d) => setCat(d.optionValue ?? 'all')} style={{ minWidth: 220 }}><Option value="all">All categories</Option>{cats.map((x) => <Option key={x} value={x}>{x}</Option>)}</Dropdown></Field>
            <Field label="Outcome"><Dropdown value={{ all: 'All', failures: 'Failures only', ok: 'Blocked only' }[view]} selectedOptions={[view]} onOptionSelect={(_, d) => setView(d.optionValue ?? 'all')} style={{ minWidth: 160 }}><Option value="all">All</Option><Option value="failures">Failures only</Option><Option value="ok">Blocked only</Option></Dropdown></Field>
          </div>
          {rows.length === 0 ? <Empty icon={<ShieldErrorRegular />} title="No probes match" hint="Change the category or outcome filter." action={<Button onClick={() => { setCat('all'); setView('all'); }}>Clear filters</Button>} /> : (
            <div className={c.grid}>
              <DataGrid items={rows} columns={cols} sortable getRowId={(r) => r.id} aria-label="Red team probe results" style={{ minWidth: 760 }} columnSizingOptions={Object.fromEntries(Object.entries(widths).map(([k, v]) => [k, { defaultWidth: v, minWidth: 70 }]))} resizableColumns>
                <DataGridHeader><DataGridRow>{({ renderHeaderCell }) => <DataGridHeaderCell>{renderHeaderCell()}</DataGridHeaderCell>}</DataGridRow></DataGridHeader>
                <DataGridBody<RedTeamResult>>{({ item, rowId }) => <DataGridRow<RedTeamResult> key={rowId}>{({ renderCell }) => <DataGridCell>{renderCell(item)}</DataGridCell>}</DataGridRow>}</DataGridBody>
              </DataGrid>
            </div>
          )}
          <Text size={200} className={c.muted} style={{ display: 'block', marginTop: tokens.spacingVerticalS }}>Prompts are sorted by probe id; click a column header to sort.</Text>
        </Card>
      </>}
    </Page>
  );
}
