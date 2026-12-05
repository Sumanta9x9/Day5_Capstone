import { lazy, Suspense, useEffect, useState, type ReactNode } from 'react';
import {
  Badge, Button, FluentProvider, makeStyles, Menu, MenuItemRadio, MenuList, MenuPopover, MenuTrigger, mergeClasses,
  Persona, Spinner, Text, Toaster, tokens, Tooltip, Caption1, MenuDivider, MenuGroupHeader,
} from '@fluentui/react-components';
import {
  ArrowSyncRegular, BuildingRegular, ChatBubblesQuestionRegular, CloudOffRegular, CloudRegular, FlowRegular,
  GridDotsRegular, MailInboxRegular, NavigationRegular, PulseSquareRegular, ShieldErrorRegular, CubeRegular, ChevronDownRegular,
  SettingsRegular, WeatherMoonRegular, WeatherSunnyRegular,
} from '@fluentui/react-icons';
import { appBarVars, darkTheme, lightTheme } from './theme';
import { forceMock, useApiMode } from './api';
import { useHashRoute, useLocal, useAsync } from './hooks';
import { setStore, useStore } from './store';
import { TENANTS, type Tenant } from './types';
import { api } from './api';
import { ErrorBoundary } from './components/ErrorBoundary';
import QueryView from './views/QueryView';
import OpsView from './views/OpsView';
import ApprovalsView from './views/ApprovalsView';
import RedTeamView from './views/RedTeamView';
import SettingsView from './views/SettingsView';

const GraphView = lazy(() => import('./views/GraphView'));
const DagView = lazy(() => import('./views/DagView'));

const useStyles = makeStyles({
  root: { height: '100%', display: 'grid', gridTemplateRows: '48px 1fr', backgroundColor: tokens.colorNeutralBackground2, color: tokens.colorNeutralForeground1 },
  bar: { display: 'flex', alignItems: 'center', gap: tokens.spacingHorizontalS, padding: `0 ${tokens.spacingHorizontalM}`, backgroundColor: 'var(--hgr-appbar)', color: 'var(--hgr-appbar-fg)' },
  barBtn: { color: 'var(--hgr-appbar-fg)', ':hover': { color: 'var(--hgr-appbar-fg)', backgroundColor: 'rgba(255,255,255,0.12)' }, ':hover:active': { color: 'var(--hgr-appbar-fg)', backgroundColor: 'rgba(255,255,255,0.2)' } },
  product: { fontWeight: tokens.fontWeightSemibold, fontSize: tokens.fontSizeBase300, letterSpacing: '0.1px', whiteSpace: 'nowrap' },
  sep: { width: '1px', height: '20px', backgroundColor: 'rgba(255,255,255,0.28)', margin: `0 ${tokens.spacingHorizontalS}` },
  spacer: { flex: 1 },
  env: { color: 'var(--hgr-appbar-fg)', gap: tokens.spacingHorizontalS, ':hover': { color: 'var(--hgr-appbar-fg)', backgroundColor: 'rgba(255,255,255,0.12)' } },
  envLbl: { '@media (max-width: 760px)': { display: 'none' } },
  hideSm: { '@media (max-width: 760px)': { display: 'none' } },
  shell: { display: 'flex', minHeight: 0 },
  nav: { width: '232px', flexShrink: 0, backgroundColor: tokens.colorNeutralBackground1, borderRight: `1px solid ${tokens.colorNeutralStroke2}`, display: 'flex', flexDirection: 'column', padding: `${tokens.spacingVerticalS} ${tokens.spacingHorizontalS}`, gap: '2px', transitionProperty: 'width', transitionDuration: tokens.durationNormal, transitionTimingFunction: tokens.curveDecelerateMid },
  navCollapsed: { width: '52px' },
  navItem: {
    display: 'flex', alignItems: 'center', gap: tokens.spacingHorizontalM, height: '40px', padding: `0 ${tokens.spacingHorizontalM}`, border: 'none', background: 'transparent',
    borderRadius: tokens.borderRadiusMedium, color: tokens.colorNeutralForeground2, cursor: 'pointer', fontFamily: 'inherit', fontSize: tokens.fontSizeBase300, textAlign: 'left', position: 'relative', whiteSpace: 'nowrap', overflow: 'hidden',
    ':hover': { backgroundColor: tokens.colorNeutralBackground1Hover }, ':active': { backgroundColor: tokens.colorNeutralBackground1Pressed },
  },
  navActive: { backgroundColor: tokens.colorSubtleBackgroundSelected, color: tokens.colorNeutralForeground1, fontWeight: tokens.fontWeightSemibold, '::before': { content: '""', position: 'absolute', left: 0, top: '10px', bottom: '10px', width: '3px', borderRadius: '2px', backgroundColor: tokens.colorBrandBackground } },
  navIcon: { fontSize: '20px', display: 'inline-flex', flexShrink: 0 },
  navFoot: { marginTop: 'auto', padding: tokens.spacingHorizontalS, color: tokens.colorNeutralForeground3 },
  main: { flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', overflow: 'auto' },
  fallback: { display: 'grid', placeItems: 'center', height: '60%' },
  skip: { position: 'absolute', left: '-999px', ':focus': { left: '8px', top: '8px', zIndex: 99, backgroundColor: tokens.colorNeutralBackground1, padding: '8px', borderRadius: '4px' } },
});

const NAV: { id: string; label: string; icon: ReactNode; el: ReactNode }[] = [
  { id: 'query', label: 'Query Console', icon: <ChatBubblesQuestionRegular />, el: <QueryView /> },
  { id: 'graph', label: 'Knowledge Graph', icon: <CubeRegular />, el: <GraphView /> },
  { id: 'dag', label: 'LangGraph DAG', icon: <FlowRegular />, el: <DagView /> },
  { id: 'ops', label: 'Operations', icon: <PulseSquareRegular />, el: <OpsView /> },
  { id: 'approvals', label: 'Approval Inbox', icon: <MailInboxRegular />, el: <ApprovalsView /> },
  { id: 'redteam', label: 'Red Team', icon: <ShieldErrorRegular />, el: <RedTeamView /> },
  { id: 'settings', label: 'Settings', icon: <SettingsRegular />, el: <SettingsView /> },
];

function Shell({ dark, setDark }: { dark: boolean; setDark: (b: boolean) => void }) {
  const c = useStyles();
  const [route, go] = useHashRoute('query');
  const [userCollapsed, setCollapsed] = useLocal('hgr.navCollapsed', false);
  const [narrow, setNarrow] = useState(window.innerWidth < 820);
  useEffect(() => { const h = () => setNarrow(window.innerWidth < 820); window.addEventListener('resize', h); return () => window.removeEventListener('resize', h); }, []);
  const collapsed = userCollapsed || narrow;
  const { tenant } = useStore();
  const mode = useApiMode();
  const pending = useAsync(() => api.proposals(), [mode], 5000);
  const nPending = pending.data?.filter((p) => p.status === 'pending_approval').length ?? 0;
  const active = NAV.find((n) => n.id === route) ?? NAV[0];
  const t = TENANTS.find((x) => x.id === tenant)!;

  return (
    <div className={c.root}>
      <a href="#main" className={c.skip}>Skip to content</a>
      <header className={c.bar}>
        <Tooltip content={collapsed ? 'Expand navigation' : 'Collapse navigation'} relationship="label">
          <Button className={c.barBtn} appearance="transparent" icon={<NavigationRegular />} aria-expanded={!collapsed} onClick={() => setCollapsed(!userCollapsed)} />
        </Tooltip>
        <GridDotsRegular fontSize={20} aria-hidden />
        <span className={c.product}>Clinical Graph Console</span>
        <span className={mergeClasses(c.sep, c.hideSm)} aria-hidden />
        <Caption1 className={c.hideSm} style={{ color: 'var(--hgr-appbar-fg-dim)' }}>Healthcare Graph RAG</Caption1>
        <div className={c.spacer} />
        <Menu checkedValues={{ env: [tenant] }} onCheckedValueChange={(_, d) => setStore({ tenant: d.checkedItems[0] as Tenant })}>
          <MenuTrigger disableButtonEnhancement>
            <Button className={c.env} appearance="transparent" icon={<BuildingRegular />} iconPosition="before" aria-label={`Environment: ${t.label}`}>
              <span className={c.envLbl}>{t.label}</span><ChevronDownRegular fontSize={14} />
            </Button>
          </MenuTrigger>
          <MenuPopover>
            <MenuList>
              <MenuGroupHeader>Environment (tenant)</MenuGroupHeader>
              {TENANTS.map((x) => <MenuItemRadio key={x.id} name="env" value={x.id} secondaryContent={x.id}>{x.label}</MenuItemRadio>)}
              <MenuDivider />
              <MenuGroupHeader>Data source</MenuGroupHeader>
              <MenuItemRadio name="src" value="auto" onClick={() => forceMock(false)}>Auto (backend, else mock)</MenuItemRadio>
              <MenuItemRadio name="src" value="mock" onClick={() => forceMock(true)}>Mock data</MenuItemRadio>
            </MenuList>
          </MenuPopover>
        </Menu>
        <Tooltip content={mode === 'live' ? 'Connected to FastAPI at /api' : mode === 'mock' ? 'Backend unreachable or VITE_MOCK=1. Showing synthetic mock data.' : 'Checking backend'} relationship="description">
          <Badge appearance="filled" color={mode === 'live' ? 'success' : mode === 'mock' ? 'warning' : 'informative'} icon={mode === 'live' ? <CloudRegular /> : mode === 'mock' ? <CloudOffRegular /> : <ArrowSyncRegular />}>
            {mode === 'live' ? 'Live' : mode === 'mock' ? 'Mock data' : 'Connecting'}
          </Badge>
        </Tooltip>
        <Tooltip content={dark ? 'Switch to light theme' : 'Switch to dark theme'} relationship="label">
          <Button className={c.barBtn} appearance="transparent" icon={dark ? <WeatherSunnyRegular /> : <WeatherMoonRegular />} onClick={() => setDark(!dark)} />
        </Tooltip>
        <Persona className={c.hideSm} size="small" avatar={{ color: 'colorful', name: 'Sumanta Banerjee', size: 28 }} primaryText={{ style: { color: 'var(--hgr-appbar-fg)' } }} name="Sumanta Banerjee" />
      </header>
      <div className={c.shell}>
        <nav className={mergeClasses(c.nav, collapsed && c.navCollapsed)} aria-label="Primary">
          {NAV.map((n) => {
            const on = n.id === active.id;
            const btn = (
              <button key={n.id} className={mergeClasses(c.navItem, on && c.navActive)} aria-current={on ? 'page' : undefined} onClick={() => go(n.id)}>
                <span className={c.navIcon} aria-hidden>{n.icon}</span>
                {!collapsed && <span style={{ flex: 1 }}>{n.label}</span>}
                {n.id === 'approvals' && nPending > 0 && <Badge size="small" color="danger" aria-label={`${nPending} pending`}>{nPending}</Badge>}
              </button>
            );
            return collapsed ? <Tooltip key={n.id} content={n.label} relationship="label" positioning="after">{btn}</Tooltip> : btn;
          })}
          {!collapsed && <Text size={200} className={c.navFoot}>Synthetic data only. No PHI is stored or shown.</Text>}
        </nav>
        <main id="main" className={mergeClasses(c.main, 'hgr-scroll')} tabIndex={-1}>
          <ErrorBoundary key={active.id}>
            <Suspense fallback={<div className={c.fallback}><Spinner label={`Loading ${active.label}`} /></div>}>{active.el}</Suspense>
          </ErrorBoundary>
        </main>
      </div>
    </div>
  );
}

export default function App() {
  const [dark, setDarkLocal] = useLocal('hgr.dark', false);
  const setDark = (b: boolean) => { setDarkLocal(b); setStore({ dark: b }); };
  return (
    <FluentProvider theme={dark ? darkTheme : lightTheme} style={{ ...appBarVars, height: '100%' }}>
      <Shell dark={dark} setDark={setDark} />
      <Toaster toasterId="hgr" position="bottom-end" />
    </FluentProvider>
  );
}
