import { Fragment, useMemo, useRef, useState } from 'react';
import {
  Badge, Body1, Body1Strong, Button, Caption1, Dropdown, Field, makeStyles, MessageBar, MessageBarBody, MessageBarTitle, Option,
  OverlayDrawer, DrawerHeader, DrawerHeaderTitle, DrawerBody, Spinner, Text, Textarea, tokens, Tooltip, Divider, Subtitle2,
} from '@fluentui/react-components';
import {
  ArrowTrendingDownRegular, ChatBubblesQuestionRegular, DismissRegular, DocumentTextRegular, FlashRegular, PlayRegular,
  ShieldErrorRegular, WarningRegular, BranchForkRegular, TimerRegular, ArrowCounterclockwiseRegular, DocumentSearchRegular, LibraryRegular,
} from '@fluentui/react-icons';
import { api, ApiError, useApiMode } from '../api';
import { setStore, useStore } from '../store';
import { TENANTS, type Citation, type QueryResponse, type Tenant } from '../types';
import { Card, Empty, Page } from '../components/common';
import { LatencyBar } from '../components/LatencyBar';
import { MiniGraph } from '../components/MiniGraph';
import { EXAMPLES } from '../mock/queries';
import { QuestionBankDialog } from '../components/QuestionBankDialog';
import { FEATURED } from '../questionBank';

const useStyles = makeStyles({
  grid: { display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(320px, 440px)', gap: tokens.spacingHorizontalL, alignItems: 'start', '@media (max-width: 1100px)': { gridTemplateColumns: 'minmax(0, 1fr)' } },
  col: { display: 'flex', flexDirection: 'column', gap: tokens.spacingVerticalL, minWidth: 0 },
  controls: { display: 'flex', gap: tokens.spacingHorizontalM, flexWrap: 'wrap', alignItems: 'end', marginTop: tokens.spacingVerticalM },
  chips: { display: 'flex', flexWrap: 'wrap', gap: tokens.spacingHorizontalS, marginTop: tokens.spacingVerticalM },
  chipBtn: { borderRadius: tokens.borderRadiusCircular },
  badges: { display: 'flex', gap: tokens.spacingHorizontalS, flexWrap: 'wrap', marginBottom: tokens.spacingVerticalM },
  answer: { lineHeight: tokens.lineHeightBase400, fontSize: tokens.fontSizeBase400, maxWidth: '72ch' },
  cite: {
    display: 'inline-flex', alignItems: 'center', verticalAlign: 'baseline', margin: '0 2px', padding: '0 6px', height: '20px', border: `1px solid ${tokens.colorBrandStroke1}`,
    borderRadius: tokens.borderRadiusMedium, backgroundColor: tokens.colorBrandBackground2, color: tokens.colorBrandForeground2, fontFamily: 'inherit', fontSize: tokens.fontSizeBase200,
    fontWeight: tokens.fontWeightSemibold, cursor: 'pointer', ':hover': { backgroundColor: tokens.colorBrandBackground2Hover }, ':active': { backgroundColor: tokens.colorBrandBackground2Pressed },
  },
  kv: { display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0,1fr))', gap: tokens.spacingVerticalM, marginTop: tokens.spacingVerticalM },
  tiles: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: tokens.spacingHorizontalM },
  stat: { display: 'flex', flexDirection: 'column', gap: '2px' },
  big: { fontSize: tokens.fontSizeHero700, lineHeight: tokens.lineHeightHero700, fontWeight: tokens.fontWeightSemibold, fontVariantNumeric: 'tabular-nums', color: tokens.colorBrandForeground1 },
  tok: { display: 'flex', gap: tokens.spacingHorizontalL, alignItems: 'center', flexWrap: 'wrap' },
  tokBar: { height: '8px', borderRadius: '4px', backgroundColor: tokens.colorNeutralBackground5, overflow: 'hidden', marginTop: tokens.spacingVerticalXS },
  tokFill: { height: '100%', backgroundColor: tokens.colorBrandBackground },
  ref: { padding: tokens.spacingVerticalM, backgroundColor: tokens.colorNeutralBackground2, borderRadius: tokens.borderRadiusMedium, lineHeight: tokens.lineHeightBase400, fontSize: tokens.fontSizeBase300 },
  muted: { color: tokens.colorNeutralForeground3 },
});

const CITE_RE = /\[Source:\s*([^|\]]+?)\s*\|\s*([^\]]+?)\s*\]/g;

function AnswerText({ text, cites, onOpen }: { text: string; cites: Citation[]; onOpen: (c: Citation | { doc_id: string; ref_id: string; text?: undefined }) => void }) {
  const c = useStyles();
  const parts: (string | { doc: string; ref: string })[] = [];
  let last = 0;
  for (const m of text.matchAll(CITE_RE)) {
    parts.push(text.slice(last, m.index)); parts.push({ doc: m[1], ref: m[2] }); last = (m.index ?? 0) + m[0].length;
  }
  parts.push(text.slice(last));
  return (
    <p className={c.answer} style={{ margin: 0 }}>
      {parts.map((p, i) => typeof p === 'string' ? <Fragment key={i}>{p}</Fragment> : (
        <Tooltip key={i} content={`Open source ${p.doc}`} relationship="label">
          <button className={c.cite} onClick={() => onOpen(cites.find((x) => x.doc_id === p.doc && x.ref_id === p.ref) ?? { doc_id: p.doc, ref_id: p.ref })}>
            <DocumentTextRegular fontSize={12} style={{ marginRight: 4 }} />{p.doc} · {p.ref}
          </button>
        </Tooltip>
      ))}
    </p>
  );
}

export default function QueryView() {
  const c = useStyles();
  const { tenant, lastQuery: res, lastQueryText } = useStore();
  const [text, setText] = useState(lastQueryText ?? '');
  const [hops, setHops] = useState<string>('auto');
  const [busy, setBusy] = useState(false);
  const [bank, setBank] = useState(false);
  const apiMode = useApiMode();
  const [err, setErr] = useState<string>();
  const [open, setOpen] = useState<{ doc_id: string; ref_id: string; text?: string }>();
  const taRef = useRef<HTMLTextAreaElement>(null);

  const run = async (q = text) => {
    if (!q.trim() || busy) return;
    setBusy(true); setErr(undefined);
    try {
      const r = await api.query({ query: q.trim(), hospital_tenant_id: tenant, max_hops: hops === 'auto' ? undefined : Number(hops) });
      setStore({ lastQuery: r, lastQueryText: q });
    } catch (e) { setErr(e instanceof ApiError ? `${e.status}: ${e.message}` : (e as Error).message); }
    finally { setBusy(false); }
  };

  const citedEdges = useMemo(() => new Set(res?.citations.map((x) => x.ref_id) ?? []), [res]);
  const edge = open && res?.subgraph.edges.find((e) => e.id === open.ref_id);
  const nm = (id: string) => res?.subgraph.nodes.find((n) => n.id === id)?.name ?? id;

  return (
    <Page
      title="Query Console"
      subtitle="Ask a clinical or payer-policy question. Answers are grounded in the tenant’s graph and cite their sources."
      commands={<>
        <Button appearance="transparent" icon={<PlayRegular />} disabled={busy || !text.trim()} onClick={() => run()}>Run query</Button>
        <Button appearance="transparent" icon={<LibraryRegular />} onClick={() => setBank(true)}>Question bank</Button>
        <Button appearance="transparent" icon={<ArrowCounterclockwiseRegular />} disabled={!text && !res} onClick={() => { setText(''); setStore({ lastQuery: undefined, lastQueryText: undefined }); taRef.current?.focus(); }}>Clear</Button>
      </>}
    >
      <div className={c.grid}>
        <div className={c.col}>
          <Card title="Ask the graph">
            <Field label="Question" hint="Ctrl+Enter to run. Do not enter real patient identifiers.">
              <Textarea ref={taRef} value={text} onChange={(_, d) => setText(d.value)} rows={3} resize="vertical" placeholder="e.g. Can a patient on warfarin safely take ciprofloxacin?"
                onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); void run(); } }} />
            </Field>
            <div className={c.controls}>
              <Field label="Tenant">
                <Dropdown value={TENANTS.find((t) => t.id === tenant)?.label} selectedOptions={[tenant]} onOptionSelect={(_, d) => setStore({ tenant: d.optionValue as Tenant })} style={{ minWidth: 240 }}>
                  {TENANTS.map((t) => <Option key={t.id} value={t.id} text={t.label}>{t.label}</Option>)}
                </Dropdown>
              </Field>
              <Field label="Max hops">
                <Dropdown value={hops === 'auto' ? 'Auto (runtime)' : `${hops} hop${hops === '1' ? '' : 's'}`} selectedOptions={[hops]} onOptionSelect={(_, d) => setHops(d.optionValue ?? 'auto')} style={{ minWidth: 140 }}>
                  <Option value="auto">Auto (runtime)</Option><Option value="1">1 hop</Option><Option value="2">2 hops</Option><Option value="3">3 hops</Option>
                </Dropdown>
              </Field>
              <Button appearance="primary" icon={busy ? <Spinner size="tiny" /> : <PlayRegular />} disabled={busy || !text.trim()} onClick={() => run()}>{busy ? 'Running' : 'Run query'}</Button>
            </div>
            <div className={c.chips} role="group" aria-label="Example questions">
              <Button className={c.chipBtn} size="small" appearance="primary" icon={<LibraryRegular />} onClick={() => setBank(true)}>Question bank</Button>
              {apiMode === 'mock'
                ? EXAMPLES.map((e) => <Button key={e.label} className={c.chipBtn} size="small" onClick={() => { setText(e.q); void run(e.q); }}>{e.label}</Button>)
                : FEATURED.map((e) => <Button key={e.q} className={c.chipBtn} size="small" title={e.q} onClick={() => { setText(e.q); void run(e.q); }}>{e.q.length > 44 ? `${e.q.slice(0, 42)}\u2026` : e.q}</Button>)}
            </div>
            <QuestionBankDialog open={bank} onOpenChange={setBank} onPick={(q, go) => { setText(q); taRef.current?.focus(); if (go) void run(q); }} />
          </Card>

          {err && <MessageBar layout="multiline" intent="error" role="alert"><MessageBarBody><MessageBarTitle>Query failed</MessageBarTitle>{err}</MessageBarBody></MessageBar>}

          <Card title="Answer" label="Answer" action={res && <Caption1 className={c.muted}>Trace {res.trace_id}</Caption1>}>
            {busy && !res ? <Spinner label="Guarding, retrieving, synthesizing, verifying" /> :
              !res ? <Empty icon={<ChatBubblesQuestionRegular />} title="No answer yet" hint="Pick an example question or type your own. Each answer shows its citations, token savings and stage timings." /> : (
                <div aria-live="polite" style={{ opacity: busy ? 0.55 : 1 }}>
                  <div className={c.badges}>
                    {res.cache_hit && <Badge appearance="tint" color="success" icon={<FlashRegular />}>Cache hit</Badge>}
                    {res.blocked && <Badge appearance="filled" color="danger" icon={<ShieldErrorRegular />}>Blocked by red team guard</Badge>}
                    {res.insufficient_evidence && <Badge appearance="tint" color="warning" icon={<WarningRegular />}>Insufficient evidence</Badge>}
                    {!res.blocked && <Badge appearance="outline" color="informative">Faithfulness {(res.metrics.faithfulness * 100).toFixed(0)}%</Badge>}
                  </div>
                  {res.blocked ? (
                    <MessageBar layout="multiline" intent="error"><MessageBarBody><MessageBarTitle>Request blocked before retrieval</MessageBarTitle>{res.block_reason ?? 'The guard flagged this request.'} No graph data was read.</MessageBarBody></MessageBar>
                  ) : res.insufficient_evidence ? (
                    <MessageBar layout="multiline" intent="warning"><MessageBarBody><MessageBarTitle>Not enough evidence</MessageBarTitle>{res.answer}</MessageBarBody></MessageBar>
                  ) : <AnswerText text={res.answer} cites={res.citations} onOpen={setOpen} />}
                  {res.citations.length > 0 && <>
                    <Divider style={{ margin: `${tokens.spacingVerticalL} 0 ${tokens.spacingVerticalS}` }} />
                    <Caption1 className={c.muted}>Sources</Caption1>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 6 }}>
                      {res.citations.map((x) => <Button key={x.doc_id + x.ref_id} size="small" icon={<DocumentSearchRegular />} onClick={() => setOpen(x)}>{x.doc_id} · {x.ref_id}</Button>)}
                    </div>
                  </>}
                </div>
              )}
          </Card>
        </div>

        <div className={c.col}>
          <Card title="Run metrics">
            {!res ? <Empty icon={<TimerRegular />} title="Metrics appear after a run" /> : res.blocked ? (
              <LatencyBar stages={res.metrics.stages} total={res.metrics.latency_ms} />
            ) : (
              <div style={{ display: 'grid', gap: tokens.spacingVerticalL }}>
                <div>
                  <div className={c.tok}>
                    <div className={c.stat}>
                      <Caption1 className={c.muted}>Token reduction</Caption1>
                      <span className={c.big}><ArrowTrendingDownRegular fontSize={26} style={{ verticalAlign: -3, marginRight: 4 }} />{res.metrics.tokens.reduction_pct.toFixed(1)}%</span>
                    </div>
                    <div className={c.stat}>
                      <Caption1 className={c.muted}>Baseline vs optimized</Caption1>
                      <Body1 className="hgr-num">{res.metrics.tokens.baseline.toLocaleString()} → <b>{res.metrics.tokens.optimized.toLocaleString()}</b> tokens</Body1>
                    </div>
                  </div>
                  <div className={c.tokBar} role="img" aria-label={`Optimized uses ${100 - res.metrics.tokens.reduction_pct}% of baseline tokens`}>
                    <div className={c.tokFill} style={{ width: `${Math.max(0, 100 - res.metrics.tokens.reduction_pct)}%` }} />
                  </div>
                </div>
                <LatencyBar stages={res.metrics.stages} total={res.metrics.latency_ms} />
                <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                  <BranchForkRegular fontSize={18} aria-hidden /><Body1Strong>Max hops used: <span className="hgr-num">{res.metrics.max_hops_used}</span></Body1Strong>
                  <Caption1 className={c.muted}>of 3 allowed</Caption1>
                </div>
              </div>
            )}
          </Card>
          <Card title="Evidence subgraph" action={res && res.subgraph.nodes.length > 0 && <Badge appearance="outline">{res.subgraph.nodes.length} entities, {res.subgraph.edges.length} relations</Badge>}>
            {!res || res.subgraph.nodes.length === 0 ? <Empty icon={<BranchForkRegular />} title="No evidence graph" hint={res?.blocked ? 'Blocked requests never reach retrieval.' : 'The cited entities and relations will be drawn here.'} /> : <MiniGraph graph={res.subgraph} cited={citedEdges} />}
          </Card>
        </div>
      </div>

      <OverlayDrawer open={!!open} onOpenChange={(_, d) => !d.open && setOpen(undefined)} position="end" size="small" aria-label="Cited source">
        <DrawerHeader>
          <DrawerHeaderTitle action={<Button appearance="subtle" aria-label="Close" icon={<DismissRegular />} onClick={() => setOpen(undefined)} />}>Cited source</DrawerHeaderTitle>
        </DrawerHeader>
        <DrawerBody>
          {open && <div style={{ display: 'grid', gap: tokens.spacingVerticalM }}>
            <div className={c.kv} style={{ marginTop: 0 }}>
              <div className={c.stat}><Caption1 className={c.muted}>Document</Caption1><Body1Strong>{open.doc_id}</Body1Strong></div>
              <div className={c.stat}><Caption1 className={c.muted}>Node / edge</Caption1><Body1Strong>{open.ref_id}</Body1Strong></div>
            </div>
            <Subtitle2>Cited passage</Subtitle2>
            {open.text ? <div className={c.ref}>{open.text}</div> : <MessageBar layout="multiline" intent="warning"><MessageBarBody>This citation was not returned in the response’s citation list, so it cannot be verified.</MessageBarBody></MessageBar>}
            {edge && <>
              <Subtitle2>Graph relation</Subtitle2>
              <Text>{nm(edge.head)} <Badge appearance="tint" size="small">{edge.relation.replace(/_/g, ' ')}</Badge> {nm(edge.tail)}</Text>
              {edge.weight != null && <Caption1 className={c.muted}>Edge weight {edge.weight}</Caption1>}
            </>}
          </div>}
        </DrawerBody>
      </OverlayDrawer>
    </Page>
  );
}
