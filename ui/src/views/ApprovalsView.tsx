import { useEffect, useMemo, useState } from 'react';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  shorthands, Badge, Body1Strong, Button, Caption1, Field, Input, makeStyles, MessageBar, MessageBarBody, MessageBarTitle, ProgressBar, Subtitle2, Tab, TabList, Text, tokens,
  Toast, ToastBody, ToastTitle, useToastController, mergeClasses, Divider,
} from '@fluentui/react-components';
import { ArrowClockwiseRegular, CheckmarkRegular, DismissRegular, MailInboxRegular, BookRegular, LightbulbRegular, ArrowRepeatAllRegular } from '@fluentui/react-icons';
import { api, ApiError } from '../api';
import { useAsync, useLocal } from '../hooks';
import type { Incident, Proposal, RunbookEntry } from '../types';
import { Card, Empty, ErrorBar, Loading, Page, timeAgo } from '../components/common';
import { PathChips } from './OpsView';

const useStyles = makeStyles({
  layout: { display: 'grid', gridTemplateColumns: 'minmax(280px, 380px) minmax(0,1fr)', gap: tokens.spacingHorizontalL, alignItems: 'start', '@media (max-width: 900px)': { gridTemplateColumns: 'minmax(0,1fr)' } },
  list: { display: 'grid', gap: '4px', marginTop: tokens.spacingVerticalS },
  item: { display: 'grid', gap: '6px', textAlign: 'left', padding: tokens.spacingVerticalM, borderRadius: tokens.borderRadiusMedium, border: `1px solid ${tokens.colorNeutralStroke2}`, background: tokens.colorNeutralBackground1, cursor: 'pointer', color: 'inherit', fontFamily: 'inherit', ':hover': { backgroundColor: tokens.colorNeutralBackground1Hover } },
  sel: { ...shorthands.borderColor(tokens.colorBrandStroke1), backgroundColor: tokens.colorBrandBackground2 },
  row: { display: 'flex', justifyContent: 'space-between', gap: tokens.spacingHorizontalS, alignItems: 'center' },
  md: { lineHeight: tokens.lineHeightBase400, maxWidth: '78ch', '& h1': { fontSize: tokens.fontSizeBase500, margin: '0 0 8px' }, '& h2': { fontSize: tokens.fontSizeBase400, margin: '16px 0 6px' }, '& table': { borderCollapse: 'collapse', width: '100%', fontSize: tokens.fontSizeBase200 }, '& th, & td': { border: `1px solid ${tokens.colorNeutralStroke2}`, padding: '4px 8px', textAlign: 'left' }, '& th': { backgroundColor: tokens.colorNeutralBackground2 }, '& code': { fontFamily: tokens.fontFamilyMonospace, backgroundColor: tokens.colorNeutralBackground3, padding: '0 4px', borderRadius: '3px' }, '& li': { marginBottom: '2px' } },
  hyp: { display: 'grid', gap: tokens.spacingVerticalS, margin: 0, padding: 0, listStyle: 'none' },
  hypItem: { display: 'grid', gap: '4px' },
  actions: { display: 'flex', gap: tokens.spacingHorizontalM, flexWrap: 'wrap', alignItems: 'end' },
  muted: { color: tokens.colorNeutralForeground3 },
  entry: { padding: tokens.spacingHorizontalM, backgroundColor: tokens.colorNeutralBackground2, borderRadius: tokens.borderRadiusMedium, fontFamily: tokens.fontFamilyMonospace, fontSize: tokens.fontSizeBase200, whiteSpace: 'pre-wrap', margin: 0, overflowX: 'auto' },
});

const intent = (s: Proposal['status']) => (s === 'approved' ? 'success' : s === 'rejected' ? 'danger' : 'important');
const statusLabel = (s: Proposal['status']) => (s === 'pending_approval' ? 'Pending approval' : s === 'approved' ? 'Approved' : 'Rejected');

export default function ApprovalsView() {
  const c = useStyles();
  const [filter, setFilter] = useState<'pending' | 'all'>('pending');
  const [selId, setSelId] = useState<string>();
  const [reviewer, setReviewer] = useLocal('hgr.reviewer', '');
  const [busy, setBusy] = useState<'approve' | 'reject'>();
  const [err, setErr] = useState<string>();
  const [created, setCreated] = useState<Record<string, RunbookEntry | undefined>>({});
  const [via, setVia] = useState<Record<string, string | undefined>>({});
  const { dispatchToast } = useToastController('hgr');
  const { data, error, loading, reload } = useAsync(async () => {
    const [proposals, incidents, runbook] = await Promise.all([api.proposals(), api.incidents(), api.runbook()]);
    return { proposals, incidents, runbook };
  }, [], 5000);

  const shown = useMemo(() => (data?.proposals ?? []).filter((p) => filter === 'all' || p.status === 'pending_approval'), [data, filter]);
  const sel = data?.proposals.find((p) => p.id === selId) ?? shown[0];
  useEffect(() => { setErr(undefined); }, [sel?.id]);
  const inc: Incident | undefined = data?.incidents.find((i) => i.id === sel?.incident_id);
  const entry = sel ? created[sel.id] ?? data?.runbook.find((r) => r.source === 'approved_rca' && inc && r.symptom === inc.kind) : undefined;
  const nPending = data?.proposals.filter((p) => p.status === 'pending_approval').length ?? 0;

  const decide = async (action: 'approve' | 'reject') => {
    if (!sel || !reviewer.trim()) return;
    setBusy(action); setErr(undefined);
    try {
      const r = await api.decide(sel.id, action, reviewer.trim());
      setFilter('all'); setSelId(sel.id);
      setVia((m) => ({ ...m, [sel.id]: r.via }));
      if (r.runbook_entry) setCreated((m) => ({ ...m, [sel.id]: r.runbook_entry }));
      dispatchToast(<Toast><ToastTitle>{action === 'approve' ? 'Proposal approved' : 'Proposal rejected'}</ToastTitle><ToastBody>{sel.id} {action === 'approve' ? 'was written to the runbook.' : 'will not change the live system.'}</ToastBody></Toast>, { intent: action === 'approve' ? 'success' : 'info' });
      reload();
    } catch (e) { setErr(e instanceof ApiError ? `${e.status}: ${e.message}` : (e as Error).message); }
    finally { setBusy(undefined); }
  };

  return (
    <Page
      title="Approval Inbox"
      subtitle="RCA only proposes. A human reviews each fix before SRE may learn it."
      commands={<Button appearance="transparent" icon={<ArrowClockwiseRegular />} onClick={reload}>Refresh</Button>}
    >
      {error && <ErrorBar error={error} onRetry={reload} what="proposals" />}
      {loading && <Loading label="Loading proposals" rows={5} />}
      {data && <div className={c.layout}>
        <Card title="Proposals" action={<Badge color={nPending ? 'danger' : 'subtle'} appearance="filled">{nPending} pending</Badge>}>
          <TabList size="small" selectedValue={filter} onTabSelect={(_, d) => setFilter(d.value as typeof filter)}><Tab value="pending">Pending</Tab><Tab value="all">All</Tab></TabList>
          {shown.length === 0 ? <Empty icon={<MailInboxRegular />} title={filter === 'pending' ? 'Inbox is clear' : 'No proposals yet'} hint="Inject the unknown embedding drift incident from Operations to make RCA raise a proposal." /> : (
            <div className={c.list}>{shown.map((p) => (
              <button key={p.id} className={mergeClasses(c.item, sel?.id === p.id && c.sel)} aria-pressed={sel?.id === p.id} onClick={() => setSelId(p.id)}>
                <div className={c.row}><Body1Strong>{p.id}</Body1Strong><Badge appearance="tint" color={intent(p.status)}>{statusLabel(p.status)}</Badge></div>
                <Text size={300}>{p.fix}</Text>
                <Caption1 className={c.muted}>{p.incident_id} · {timeAgo(p.created)}</Caption1>
              </button>))}</div>
          )}
        </Card>

        {!sel ? <Card><Empty icon={<LightbulbRegular />} title="Select a proposal to review" /></Card> : (
          <div style={{ display: 'grid', gap: tokens.spacingVerticalL, minWidth: 0 }}>
            <Card title={`Proposal ${sel.id}`} action={<Badge appearance="filled" color={intent(sel.status)}>{statusLabel(sel.status)}</Badge>}>
              <div style={{ display: 'grid', gap: tokens.spacingVerticalM }}>
                <div><Caption1 className={c.muted}>Proposed fix</Caption1><div><Subtitle2>{sel.fix}</Subtitle2></div></div>
                <div><Caption1 className={c.muted}>Rationale</Caption1><div><Text>{sel.rationale}</Text></div></div>
                {inc && <div><Caption1 className={c.muted}>Incident {inc.id}</Caption1><PathChips path={inc.agent_path} /></div>}
                {sel.status === 'pending_approval' ? (
                  <>
                    <Divider />
                    <div className={c.actions}>
                      <Field label="Reviewer name" required validationMessage={!reviewer.trim() ? 'Enter your name to record the approval.' : undefined} validationState={!reviewer.trim() ? 'none' : undefined}>
                        <Input value={reviewer} onChange={(_, d) => setReviewer(d.value)} placeholder="e.g. Sumanta Banerjee" style={{ minWidth: 220 }} />
                      </Field>
                      <Button appearance="primary" icon={<CheckmarkRegular />} disabled={!reviewer.trim() || !!busy} onClick={() => decide('approve')}>{busy === 'approve' ? 'Approving' : 'Approve and add to runbook'}</Button>
                      <Button icon={<DismissRegular />} disabled={!reviewer.trim() || !!busy} onClick={() => decide('reject')}>{busy === 'reject' ? 'Rejecting' : 'Reject'}</Button>
                    </div>
                    {busy && <ProgressBar />}
                    {err && <MessageBar intent="error" role="alert"><MessageBarBody><MessageBarTitle>Decision not recorded</MessageBarTitle>{err}</MessageBarBody></MessageBar>}
                  </>
                ) : sel.status === 'approved' ? (
                  <>
                    <MessageBar layout="multiline" intent="success" icon={<BookRegular />}><MessageBarBody><MessageBarTitle>Runbook entry created</MessageBarTitle>
                      SRE can now apply this fix on its own.{via[sel.id] === 'incident_graph' && <> Resumed paused incident graph (LangGraph interrupt).</>}</MessageBarBody></MessageBar>
                    {entry && <pre className={c.entry}>{JSON.stringify(entry, null, 2)}</pre>}
                    <MessageBar layout="multiline" intent="info" icon={<ArrowRepeatAllRegular />}><MessageBarBody><MessageBarTitle>Repeat the incident to see SRE resolve it directly</MessageBarTitle>Go to Operations, then Inject incident, then {inc?.kind.replace(/_/g, ' ') ?? 'the same scenario'}. The agent path should shrink to Observability then SRE, with no RCA handoff.</MessageBarBody></MessageBar>
                  </>
                ) : <MessageBar layout="multiline" intent="warning"><MessageBarBody>Rejected. The live system was not changed and no runbook entry exists.{via[sel.id] === 'incident_graph' && <> Resumed paused incident graph (LangGraph interrupt).</>}</MessageBarBody></MessageBar>}
              </div>
            </Card>

            <Card title="RCA hypotheses">
              {!inc?.rca?.hypotheses?.length ? <Empty icon={<LightbulbRegular />} title="No hypotheses recorded" /> : (
                <ol className={c.hyp}>{inc.rca.hypotheses.map((h, i) => {
                  const o = typeof h === 'string' ? { hypothesis: h } as { hypothesis: string; confidence?: number; evidence?: string } : h;
                  return <li key={i} className={c.hypItem}>
                    <div className={c.row}><Text weight="semibold">H{i + 1}. {o.hypothesis}</Text>{o.confidence != null && <Caption1 className="hgr-num">{Math.round(o.confidence * 100)}% confidence</Caption1>}</div>
                    {o.confidence != null && <ProgressBar value={o.confidence} thickness="medium" aria-label={`Confidence ${Math.round(o.confidence * 100)}%`} />}
                    {o.evidence && <Caption1 className={c.muted}>Evidence: {o.evidence}</Caption1>}
                  </li>;
                })}</ol>
              )}
            </Card>
            <Card title="RCA report">
              {inc?.rca?.report_md ? <div className={c.md}><Markdown remarkPlugins={[remarkGfm]}>{inc.rca.report_md}</Markdown></div> : <Empty icon={<LightbulbRegular />} title="No report attached" hint="The incident has no report_md." />}
            </Card>
          </div>
        )}
      </div>}
    </Page>
  );
}
