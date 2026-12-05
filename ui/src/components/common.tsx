import { type ReactNode } from 'react';
import {
  Button, makeStyles, MessageBar, MessageBarActions, MessageBarBody, MessageBarTitle, mergeClasses, Skeleton, SkeletonItem,
  Spinner, Text, Title3, tokens, Toolbar, Body1Strong, Caption1,
} from '@fluentui/react-components';
import { ArrowClockwiseRegular } from '@fluentui/react-icons';

const useStyles = makeStyles({
  page: { display: 'flex', flexDirection: 'column', minHeight: 0, flex: 1 },
  cmd: {
    display: 'flex', alignItems: 'center', gap: tokens.spacingHorizontalS, flexWrap: 'wrap',
    padding: `${tokens.spacingVerticalXS} ${tokens.spacingHorizontalXL}`, minHeight: '44px',
    backgroundColor: tokens.colorNeutralBackground1, borderBottom: `1px solid ${tokens.colorNeutralStroke2}`,
  },
  body: { padding: `${tokens.spacingVerticalL} ${tokens.spacingHorizontalXL} ${tokens.spacingVerticalXXL}`, display: 'flex', flexDirection: 'column', gap: tokens.spacingVerticalL, flex: 1, minHeight: 0, '@media (max-width: 640px)': { padding: tokens.spacingHorizontalM } },
  head: { display: 'flex', flexDirection: 'column', gap: '2px' },
  card: {
    backgroundColor: tokens.colorNeutralBackground1, borderRadius: tokens.borderRadiusLarge,
    boxShadow: tokens.shadow2, border: `1px solid ${tokens.colorNeutralStroke3}`,
    display: 'flex', flexDirection: 'column', minWidth: 0,
  },
  cardHead: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: tokens.spacingHorizontalM, padding: `${tokens.spacingVerticalM} ${tokens.spacingHorizontalL} ${tokens.spacingVerticalS}` },
  cardBody: { padding: `${tokens.spacingVerticalXS} ${tokens.spacingHorizontalL} ${tokens.spacingVerticalL}`, minWidth: 0, flex: 1 },
  empty: { display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center', gap: tokens.spacingVerticalS, padding: `${tokens.spacingVerticalXXL} ${tokens.spacingHorizontalL}`, color: tokens.colorNeutralForeground3 },
  emptyIcon: { fontSize: '40px', color: tokens.colorNeutralForeground4 },
  grow: { flex: 1 },
});

export function Page({ title, subtitle, commands, children }: { title: string; subtitle?: string; commands?: ReactNode; children: ReactNode }) {
  const c = useStyles();
  return (
    <div className={c.page}>
      <Toolbar aria-label={`${title} commands`} className={c.cmd}>{commands}</Toolbar>
      <div className={c.body}>
        <div className={c.head}>
          <Title3 as="h1">{title}</Title3>
          {subtitle && <Text size={300} style={{ color: tokens.colorNeutralForeground3 }}>{subtitle}</Text>}
        </div>
        {children}
      </div>
    </div>
  );
}

export function Card({ title, action, children, className, bodyClass, label }: { title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; bodyClass?: string; label?: string }) {
  const c = useStyles();
  return (
    <section className={mergeClasses(c.card, className)} aria-label={label ?? (typeof title === 'string' ? title : undefined)}>
      {(title || action) && <div className={c.cardHead}><Body1Strong as="h2">{title}</Body1Strong>{action}</div>}
      <div className={mergeClasses(c.cardBody, bodyClass)}>{children}</div>
    </section>
  );
}

export function Empty({ icon, title, hint, action }: { icon: ReactNode; title: string; hint?: string; action?: ReactNode }) {
  const c = useStyles();
  return (
    <div className={c.empty} role="status">
      <span className={c.emptyIcon} aria-hidden>{icon}</span>
      <Body1Strong style={{ color: tokens.colorNeutralForeground2 }}>{title}</Body1Strong>
      {hint && <Caption1 style={{ maxWidth: 380 }}>{hint}</Caption1>}
      {action}
    </div>
  );
}

export function ErrorBar({ error, onRetry, what }: { error: Error; onRetry?: () => void; what: string }) {
  return (
    <MessageBar intent="error" role="alert">
      <MessageBarBody><MessageBarTitle>Could not load {what}</MessageBarTitle>{error.message}</MessageBarBody>
      {onRetry && <MessageBarActions><Button size="small" icon={<ArrowClockwiseRegular />} onClick={onRetry}>Retry</Button></MessageBarActions>}
    </MessageBar>
  );
}

export function Loading({ label = 'Loading', rows = 4 }: { label?: string; rows?: number }) {
  return (
    <div role="status" aria-label={label} style={{ display: 'grid', gap: 10 }}>
      <Skeleton aria-hidden>{Array.from({ length: rows }, (_, i) => <SkeletonItem key={i} size={16} style={{ width: `${95 - i * 12}%` }} />)}</Skeleton>
    </div>
  );
}
export const Busy = ({ label }: { label: string }) => <Spinner size="small" label={label} />;

export const pct = (v: number, d = 0) => `${(v * 100).toFixed(d)}%`;
export const ms = (v: number) => (v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${Math.round(v)} ms`);
export const timeAgo = (iso: string) => {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return `${Math.floor(s)}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return new Date(iso).toLocaleDateString();
};
