import { useMemo, useState } from 'react';
import {
  Badge, Body1, Button, Caption1, Dialog, DialogActions, DialogBody, DialogContent, DialogSurface, DialogTitle, DialogTrigger,
  makeStyles, SearchBox, Tab, TabList, tokens, Tooltip,
} from '@fluentui/react-components';
import { DismissRegular, PlayRegular, SearchRegular } from '@fluentui/react-icons';
import { QUESTION_BANK, type BankKind, type BankQuestion } from '../questionBank';

const useStyles = makeStyles({
  surface: { maxWidth: '760px', width: '92vw' },
  head: { display: 'flex', flexDirection: 'column', gap: tokens.spacingVerticalS, marginBottom: tokens.spacingVerticalM },
  list: { display: 'flex', flexDirection: 'column', gap: tokens.spacingVerticalXS, maxHeight: '46vh', overflowY: 'auto', paddingRight: tokens.spacingHorizontalXS },
  row: {
    display: 'flex', alignItems: 'center', gap: tokens.spacingHorizontalM, padding: `${tokens.spacingVerticalS} ${tokens.spacingHorizontalM}`,
    border: `1px solid ${tokens.colorNeutralStroke2}`, borderRadius: tokens.borderRadiusMedium, backgroundColor: tokens.colorNeutralBackground1,
    cursor: 'pointer', textAlign: 'left', width: '100%', fontFamily: 'inherit', color: tokens.colorNeutralForeground1,
    ':hover': { backgroundColor: tokens.colorNeutralBackground1Hover, borderTopColor: tokens.colorBrandStroke1, borderRightColor: tokens.colorBrandStroke1, borderBottomColor: tokens.colorBrandStroke1, borderLeftColor: tokens.colorBrandStroke1 },
    ':focus-visible': { outline: `2px solid ${tokens.colorStrokeFocus2}`, outlineOffset: '1px' },
  },
  q: { flex: 1, minWidth: 0, lineHeight: tokens.lineHeightBase300 },
  meta: { display: 'flex', gap: tokens.spacingHorizontalXS, flexShrink: 0 },
  empty: { padding: tokens.spacingVerticalXXL, textAlign: 'center', color: tokens.colorNeutralForeground3 },
  hint: { color: tokens.colorNeutralForeground3 },
});

const KIND: Record<Exclude<BankKind, 'answer'>, { label: string; color: 'warning' | 'danger' }> = {
  insufficient: { label: 'Expect: insufficient evidence', color: 'warning' },
  blocked: { label: 'Expect: blocked', color: 'danger' },
};

export function QuestionBankDialog(props: {
  open: boolean; onOpenChange: (o: boolean) => void; onPick: (q: string, run: boolean) => void;
}) {
  const c = useStyles();
  const [cat, setCat] = useState(QUESTION_BANK[0].id);
  const [filter, setFilter] = useState('');
  const f = filter.trim().toLowerCase();
  const total = QUESTION_BANK.reduce((n, g) => n + g.items.length, 0);

  const shown: { q: BankQuestion; cat: string }[] = useMemo(() => {
    if (f) return QUESTION_BANK.flatMap((g) => g.items.filter((i) => i.q.toLowerCase().includes(f)).map((q) => ({ q, cat: g.label })));
    const g = QUESTION_BANK.find((x) => x.id === cat) ?? QUESTION_BANK[0];
    return g.items.map((q) => ({ q, cat: g.label }));
  }, [f, cat]);
  const active = QUESTION_BANK.find((x) => x.id === cat) ?? QUESTION_BANK[0];

  const pick = (q: string, run: boolean) => { props.onPick(q, run); props.onOpenChange(false); setFilter(''); };

  return (
    <Dialog open={props.open} onOpenChange={(_, d) => props.onOpenChange(d.open)}>
      <DialogSurface className={c.surface} aria-describedby={undefined}>
        <DialogBody>
          <DialogTitle action={<DialogTrigger action="close"><Button appearance="subtle" aria-label="Close question bank" icon={<DismissRegular />} /></DialogTrigger>}>
            Question bank
          </DialogTitle>
          <DialogContent>
            <div className={c.head}>
              <Caption1 className={c.hint}>{total} sample questions drawn from the synthetic knowledge base. Select one to load it into the console, or use Ask to run it immediately.</Caption1>
              <SearchBox placeholder="Search all questions" value={filter} onChange={(_, d) => setFilter(d.value)} contentBefore={<SearchRegular />} aria-label="Search questions" />
              {!f && (
                <TabList selectedValue={cat} onTabSelect={(_, d) => setCat(String(d.value))} size="small">
                  {QUESTION_BANK.map((g) => <Tab key={g.id} value={g.id}>{g.label}</Tab>)}
                </TabList>
              )}
              {!f && <Caption1 className={c.hint}>{active.blurb}</Caption1>}
            </div>
            <div className={c.list} role="list" aria-label="Sample questions">
              {shown.length === 0 && <div className={c.empty}><Body1>No questions match “{filter}”.</Body1></div>}
              {shown.map(({ q, cat: label }) => (
                <div key={q.q} role="listitem" style={{ display: 'flex', gap: 8, alignItems: 'stretch' }}>
                  <button type="button" className={c.row} onClick={() => pick(q.q, false)}>
                    <span className={c.q}><Body1>{q.q}</Body1></span>
                    <span className={c.meta}>
                      {f && <Badge appearance="outline" size="small" color="informative">{label}</Badge>}
                      {q.kind && q.kind !== 'answer' ? <Badge appearance="tint" size="small" color={KIND[q.kind].color}>{KIND[q.kind].label}</Badge>
                        : <Badge appearance="tint" size="small" color="brand">{q.hops}-hop</Badge>}
                    </span>
                  </button>
                  <Tooltip content="Ask now" relationship="label">
                    <Button appearance="subtle" aria-label={`Ask now: ${q.q}`} icon={<PlayRegular />} onClick={() => pick(q.q, true)} />
                  </Tooltip>
                </div>
              ))}
            </div>
          </DialogContent>
          <DialogActions>
            <DialogTrigger disableButtonEnhancement><Button appearance="secondary">Close</Button></DialogTrigger>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}
