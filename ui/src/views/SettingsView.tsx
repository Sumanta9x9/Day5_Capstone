import { useState } from 'react';
import {
  Badge, Button, Caption1, Field, Input, makeStyles, MessageBar, MessageBarBody, MessageBarTitle, SpinButton, Table, TableBody, TableCell,
  TableCellLayout, TableHeader, TableHeaderCell, TableRow, Text, tokens, Tooltip,
} from '@fluentui/react-components';
import { ArrowClockwiseRegular, ArrowUndoRegular, LockClosedRegular, SaveRegular, SettingsRegular } from '@fluentui/react-icons';
import { api } from '../api';
import { useAsync, useLocal } from '../hooks';
import type { ConfigField } from '../types';
import { Card, Empty, ErrorBar, Loading, Page, timeAgo } from '../components/common';

const useStyles = makeStyles({
  split: { display: 'grid', gridTemplateColumns: 'minmax(0,2fr) minmax(280px,1fr)', gap: tokens.spacingHorizontalL, alignItems: 'start', '@media (max-width: 1100px)': { gridTemplateColumns: 'minmax(0,1fr)' } },
  scroll: { overflowX: 'auto' },
  muted: { color: tokens.colorNeutralForeground3 },
  num: { fontVariantNumeric: 'tabular-nums' },
  save: { display: 'flex', gap: tokens.spacingHorizontalM, alignItems: 'end', flexWrap: 'wrap', marginTop: tokens.spacingVerticalM },
  lock: { display: 'inline-flex', alignItems: 'center', gap: '6px' },
  kv: { display: 'flex', justifyContent: 'space-between', gap: tokens.spacingHorizontalM, padding: '8px 0', borderBottom: `1px solid ${tokens.colorNeutralStroke3}` },
});

const step = (f: ConfigField) => (f.max - f.min <= 1 ? 0.01 : 1);
const dp = (f: ConfigField) => (step(f) < 1 ? 2 : 0);
const fmt = (n: number) => (Number.isInteger(n) ? String(n) : String(+n.toFixed(3)));
const thLabel = (k: string) => k.replace(/^(kpi|sre)_/, (m) => (m === 'kpi_' ? 'KPI: ' : 'SRE: ')).replace(/_/g, ' ');

export default function SettingsView() {
  const c = useStyles();
  const [reviewer, setReviewer] = useLocal('hgr.reviewer', '');
  const [draft, setDraft] = useState<Record<string, number>>({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ intent: 'success' | 'error'; title: string; body: string }>();
  const { data, error, loading, reload } = useAsync(() => api.config(), []);

  const changed = Object.entries(draft).filter(([k, v]) => { const f = data?.fields.find((x) => x.key === k); return f && f.editable && v !== f.value; });
  const nameOk = reviewer.trim().length >= 3;

  const save = async () => {
    if (!changed.length || !nameOk) return;
    setBusy(true); setMsg(undefined);
    try {
      const r = await api.putConfig(Object.fromEntries(changed), reviewer.trim());
      setMsg({ intent: 'success', title: 'Settings applied', body: `${changed.length} field${changed.length > 1 ? 's' : ''} changed (${r.status}). The change is recorded in the audit trail.` });
      setDraft({}); reload();
    } catch (e) { setMsg({ intent: 'error', title: 'Settings not saved', body: (e as Error).message }); }
    finally { setBusy(false); }
  };

  return (
    <Page
      title="Settings"
      subtitle="The six case-study hyperparameters live in one place. Every change needs a named reviewer and is audited."
      commands={<Button appearance="transparent" icon={<ArrowClockwiseRegular />} onClick={() => { setDraft({}); reload(); }}>Reload</Button>}
    >
      {error && <ErrorBar error={error} onRetry={reload} what="settings" />}
      {loading && <Loading label="Loading settings" rows={6} />}
      {msg && <MessageBar layout="multiline" intent={msg.intent} role={msg.intent === 'error' ? 'alert' : 'status'}><MessageBarBody><MessageBarTitle>{msg.title}</MessageBarTitle>{msg.body}</MessageBarBody></MessageBar>}
      {data && <>
        <div className={c.split}>
          <Card title="Hyperparameters">
            <div className={c.scroll}>
              <Table size="medium" aria-label="Hyperparameters">
                <TableHeader><TableRow>
                  <TableHeaderCell>Setting</TableHeaderCell><TableHeaderCell>Current</TableHeaderCell><TableHeaderCell>Default</TableHeaderCell><TableHeaderCell>Range</TableHeaderCell><TableHeaderCell>New value</TableHeaderCell>
                </TableRow></TableHeader>
                <TableBody>{data.fields.map((f) => {
                  const v = draft[f.key] ?? f.value;
                  const dirty = f.editable && v !== f.value;
                  return (
                    <TableRow key={f.key}>
                      <TableCell style={{ minWidth: 230, paddingRight: 16 }}><TableCellLayout description={<code>{f.key}</code>}>{f.label}</TableCellLayout></TableCell>
                      <TableCell style={{ paddingLeft: 20 }}><Text weight="semibold" className={c.num}>{fmt(f.value)}</Text></TableCell>
                      <TableCell><Text className={`${c.num} ${c.muted}`}>{fmt(f.default)}</Text></TableCell>
                      <TableCell><Text className={`${c.num} ${c.muted}`}>{fmt(f.min)} to {fmt(f.max)}</Text></TableCell>
                      <TableCell style={{ minWidth: 230 }}>
                        {f.editable ? (
                          <SpinButton aria-label={`${f.label}, new value`} value={v} min={f.min} max={f.max} step={step(f)} precision={dp(f)}
                            appearance={dirty ? 'outline' : 'filled-darker'}
                            onChange={(_, d) => { const n = d.value ?? (d.displayValue ? Number(d.displayValue) : undefined); if (n != null && !Number.isNaN(n)) setDraft((m) => ({ ...m, [f.key]: n })); }} />
                        ) : (
                          <Tooltip relationship="description" content={f.reason || 'Read-only'}>
                            <Badge tabIndex={0} appearance="tint" color="informative" icon={<LockClosedRegular />} className={c.lock}>Read-only</Badge>
                          </Tooltip>
                        )}
                        {!f.editable && <div><Caption1 className={c.muted}>{f.reason}</Caption1></div>}
                      </TableCell>
                    </TableRow>
                  );
                })}</TableBody>
              </Table>
            </div>
            <div className={c.save}>
              <Field label="Reviewer" required validationMessage={reviewer && !nameOk ? 'Use at least 3 characters.' : undefined} hint={!reviewer ? 'Recorded in the audit trail.' : undefined}>
                <Input value={reviewer} onChange={(_, d) => setReviewer(d.value)} placeholder="e.g. Sumanta Banerjee" style={{ minWidth: 220 }} />
              </Field>
              <Button appearance="primary" icon={<SaveRegular />} disabled={!changed.length || !nameOk || busy} onClick={save}>{busy ? 'Saving' : changed.length ? `Save ${changed.length} change${changed.length === 1 ? '' : 's'}` : 'Save changes'}</Button>
              <Button icon={<ArrowUndoRegular />} disabled={!Object.keys(draft).length || busy} onClick={() => setDraft({})}>Discard</Button>
            </div>
          </Card>

          <Card title="KPI thresholds" action={<Badge appearance="outline" icon={<LockClosedRegular />}>Read-only</Badge>}>
            {Object.keys(data.thresholds).length === 0 ? <Empty icon={<SettingsRegular />} title="No thresholds reported" /> :
              Object.entries(data.thresholds).map(([k, v]) => <div key={k} className={c.kv}><Text size={300}>{thLabel(k)}</Text><Text weight="semibold" className={c.num}>{fmt(v)}</Text></div>)}
          </Card>
        </div>

        <Card title="Audit trail" action={<Badge appearance="outline">{data.audit.length}</Badge>}>
          {data.audit.length === 0 ? <Empty icon={<SettingsRegular />} title="No changes yet" hint="Applied changes appear here with the reviewer and the old and new values." /> : (
            <div className={c.scroll}><Table size="small" aria-label="Configuration audit trail">
              <TableHeader><TableRow><TableHeaderCell>Time</TableHeaderCell><TableHeaderCell>Reviewer</TableHeaderCell><TableHeaderCell>Change</TableHeaderCell></TableRow></TableHeader>
              <TableBody>{data.audit.map((a, i) => (
                <TableRow key={`${a.ts}-${i}`}>
                  <TableCell><span title={new Date(a.ts).toLocaleString()}>{timeAgo(a.ts)}</span></TableCell>
                  <TableCell>{a.reviewer}</TableCell>
                  <TableCell>{Object.entries(a.changes).map(([k, d]) => <div key={k} className={c.num}><code>{k}</code>: {fmt(d.from)} to {fmt(d.to)}</div>)}</TableCell>
                </TableRow>))}</TableBody>
            </Table></div>
          )}
        </Card>
      </>}
    </Page>
  );
}
