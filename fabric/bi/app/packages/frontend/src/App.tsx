import { useEffect, useMemo, useState } from 'react';
import { words } from './components/charts';
import { Chat } from './components/Chat';
import type { Flag } from './components/FlagDialog';
import { periodStart } from './components/hero';
import { NO_FILTERS, select, type Filters } from './data/metrics';
import type { AppData } from './data/types';
import { createUdfWriteBack } from './data/udf';
import { demoWriteBack } from './data/writeback';
import type { WriteBackSession } from './lib/auth';
import { DecisionsScreen, download } from './screens/DecisionsScreen';
import { OperationsScreen } from './screens/OperationsScreen';
import { OverviewScreen } from './screens/OverviewScreen';
import { PlanScreen, type Override, type Policy } from './screens/PlanScreen';
import { RiskScreen } from './screens/RiskScreen';
import { TrackingScreen } from './screens/TrackingScreen';

const PAGES = {
  overview: { title: 'Executive Overview', sub: 'Company-wide performance and business health', icon: 'M4 4h7v7H4z M13 4h7v4h-7z M13 11h7v9h-7z M4 14h7v6H4z' },
  tracking: { title: 'Delivery Tracking', sub: 'Trucks, order progress and delay flags', icon: 'M3 6h11v10H3z M14 10h4l3 3v3h-7 M7 18.5h.1 M17 18.5h.1' },
  products: { title: 'Products & Inventory', sub: 'Forecast, stock and reorder rules', icon: 'M12 3l8 4.5v9L12 21l-8-4.5v-9z M4 7.5l8 4.5 8-4.5 M12 12v9' },
  operations: { title: 'Business Operations', sub: 'Warehouses, fulfilment, carriers and returns', icon: 'M3 20V9l5 3V9l5 3V5h8v15z M7 16h2 M12 16h2 M17 16h1' },
  decisions: { title: 'Decision Workspace', sub: 'Late-risk orders and the actions taken', icon: 'M5 4h14v16H5z M9 9l2 2 4-4 M9 16h6' },
} as const;
type Page = keyof typeof PAGES;
/** A period is chosen from the start, so every card has something to compare with. */
const START: Filters = { ...NO_FILTERS, days: 90 };

function savedTheme(): string {
  try { return localStorage.getItem('theme') ?? 'dark'; } catch { return 'dark'; }
}

export function App({ data, source, session }: { data: AppData; source: string; session: WriteBackSession | null }) {
  const [page, setPage] = useState<Page>('overview');
  const [theme, setTheme] = useState(savedTheme);
  const [filters, setFilters] = useState<Filters>(START);
  const [user, setUser] = useState('');
  const [signInError, setSignInError] = useState('');
  const [flags, setFlags] = useState<Record<string, Flag>>({});
  const [overrides, setOverrides] = useState<Record<string, Override>>({});
  const [policies, setPolicies] = useState<Record<string, Policy>>({});
  const writeBack = useMemo(
    () => (session && user ? createUdfWriteBack(session.target, session.getToken) : demoWriteBack), [session, user]);
  const lastDate = data.meta[0].lastOrderDate.slice(0, 10);
  const { current, previous } = useMemo(() => select(data.orders, filters, lastDate), [data, filters, lastDate]);
  const flag = (id: string, f: Flag) => setFlags((s) => ({ ...s, [id]: f }));

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem('theme', theme); } catch { /* storage blocked in an embedded view */ }
  }, [theme]);

  const signIn = () => {
    setSignInError('');
    session!.signIn().then(setUser, (e: Error) => setSignInError(e.message));
  };
  const openWarehouse = (code: string) => { setFilters((f) => ({ ...f, warehouse: code })); setPage('operations'); };
  const categories = [...new Set(data.orders.map((o) => o.category).filter((c): c is string => c !== null))].sort();
  /** Model outputs narrowed by the same filters: risk by the orders in view, reorder by warehouse and category. */
  const inView = new Set(current.map((o) => o.id));
  const scoped: AppData = {
    ...data,
    riskOrders: data.riskOrders.filter((r) => inView.has(r.orderId)),
    reorder: data.reorder.filter((r) => (!filters.warehouse || r.warehouse === filters.warehouse) && (!filters.category || r.category === filters.category)),
  };
  const regions = data.regions.map((r) => r.name).sort();

  return (
    <div className="shell">
      <nav className="sidebar" aria-label="Pages">
        <div className="brand">
          <svg viewBox="0 0 40 40" width="34" height="34" aria-hidden="true">
            <rect width="40" height="40" rx="10" fill="var(--peri)" />
            <path d="M5 22 h8 l4 -11 l6 19 l4 -8 h8" fill="none" stroke="var(--cream)" strokeWidth="3" strokeLinejoin="round" />
          </svg>
          <div><h1>ShopPulse</h1><span className="brand-sub">Commerce operations</span></div>
        </div>
        <span className="nav-section">Workspace</span>
        {(Object.keys(PAGES) as Page[]).map((p) => (
          <button key={p} className="nav-item" aria-current={page === p ? 'page' : undefined} onClick={() => setPage(p)}>
            <span className="nav-icon" aria-hidden="true"><svg viewBox="0 0 24 24" width="19" height="19"><path d={PAGES[p].icon} /></svg></span>
            <span>{PAGES[p].title}</span>
          </button>
        ))}
        <p className="nav-note"><span className="status-dot" />{source}<br />Orders up to {lastDate}</p>
      </nav>

      <div className="content">
        <header className="topbar">
          <div>
            <h2>{PAGES[page].title}</h2>
            <span className="muted">{PAGES[page].sub}</span>
          </div>
          <div className="top-actions">
            {session && (user
              ? <span className="muted">Signed in: saves go to Dev</span>
              : <button onClick={signIn}>Sign in to save</button>)}
            {signInError && <span className="toast" role="alert">Sign-in failed: {signInError}</span>}
            <button role="switch" aria-checked={theme === 'dark'} aria-label="Dark mode" className="theme"
              onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>
              <span className="knob">{theme === 'dark' ? '☾' : '☀'}</span>
            </button>
          </div>
        </header>

        {page !== 'products' && (
          <div className="filters">
            <label>Period
              <select value={filters.days} onChange={(e) => setFilters({ ...filters, days: Number(e.target.value) })}>
                <option value={0}>All data</option>
                <option value={7}>Last 7 days</option>
                <option value={14}>Last 14 days</option>
                <option value={30}>Last 30 days</option>
                <option value={90}>Last 90 days</option>
              </select>
            </label>
            <label>Warehouse
              <select value={filters.warehouse} onChange={(e) => setFilters({ ...filters, warehouse: e.target.value })}>
                <option value="">All warehouses</option>
                {data.warehouses.map((w) => <option key={w.code} value={w.code}>{w.name}</option>)}
              </select>
            </label>
            <label>State
              <select value={filters.region} onChange={(e) => setFilters({ ...filters, region: e.target.value })}>
                <option value="">All states</option>
                {regions.map((r) => <option key={r}>{r}</option>)}
              </select>
            </label>
            <label>Category
              <select value={filters.category} onChange={(e) => setFilters({ ...filters, category: e.target.value })}>
                <option value="">All categories</option>
                {categories.map((c) => <option key={c} value={c}>{words(c)}</option>)}
              </select>
            </label>
            <button onClick={() => setFilters(START)}>Reset</button>
            <button onClick={() => download('orders.csv', current)}>Export CSV</button>
          </div>
        )}

        <main key={page} className="page">
          {page === 'overview' && <OverviewScreen all={data.orders} warehouses={data.warehouses} current={current} previous={previous} lastDate={lastDate} filters={filters} setFilters={setFilters} />}
          {page === 'tracking' && (
            <TrackingScreen data={data} orders={current} lastDate={lastDate} writeBack={writeBack} flags={flags} onFlag={flag} onOpenWarehouse={openWarehouse} />
          )}
          {page === 'products' && (
            <PlanScreen data={data} filters={filters} setFilters={setFilters} writeBack={writeBack} overrides={overrides} policies={policies}
              onOverride={(k, v) => setOverrides((s) => ({ ...s, [k]: v }))} onPolicy={(k, v) => setPolicies((s) => ({ ...s, [k]: v }))} />
          )}
          {page === 'operations' && <OperationsScreen data={scoped} orders={current} warehouse={filters.warehouse}
            onWarehouse={(code) => setFilters({ ...filters, warehouse: code })}
            period={{ current, previous, days: filters.days, lastDate, from: periodStart(data.orders, filters.days, lastDate) }} />}
          {page === 'decisions' && (
            <div className="screen">
              <DecisionsScreen data={data} flags={flags} overrides={overrides} policies={policies} />
              <RiskScreen data={scoped} writeBack={writeBack} flags={flags} onFlag={flag} />
            </div>
          )}
        </main>
        <footer>
          Real marketplace data (Olist) relocated to Germany; warehouse and carrier events are simulated.
          {user ? ' Entries are saved to the Dev database.' : ' Write-back is in demo mode: nothing is saved.'}
        </footer>
      </div>
      <Chat orders={current} data={scoped} lastDate={lastDate} />
    </div>
  );
}
