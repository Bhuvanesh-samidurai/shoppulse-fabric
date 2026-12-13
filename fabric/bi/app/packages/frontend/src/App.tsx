import { useMemo, useState } from 'react';
import type { AppData } from './data/types';
import { createUdfWriteBack } from './data/udf';
import { demoWriteBack } from './data/writeback';
import type { WriteBackSession } from './lib/auth';
import { MapScene } from './scenes/MapScene';
import { WarehouseScene } from './scenes/WarehouseScene';
import { PlanScreen, type Override, type Policy } from './screens/PlanScreen';
import { RiskScreen, type Flag } from './screens/RiskScreen';

const TABS = { live: 'Live floor', risk: 'Risk orders', plan: 'Forecast and reorder' } as const;
type Tab = keyof typeof TABS;

export function App({ data, source, session }: { data: AppData; source: string; session: WriteBackSession | null }) {
  const [user, setUser] = useState('');
  const [signInError, setSignInError] = useState('');
  const [tab, setTab] = useState<Tab>('live');
  const [warehouse, setWarehouse] = useState<string | null>(null);
  const [flags, setFlags] = useState<Record<string, Flag>>({});
  const [overrides, setOverrides] = useState<Record<string, Override>>({});
  const [policies, setPolicies] = useState<Record<string, Policy>>({});
  const writeBack = useMemo(
    () => (session && user ? createUdfWriteBack(session.target, session.getToken) : demoWriteBack), [session, user]);
  const signIn = () => {
    setSignInError('');
    session!.signIn().then(setUser, (e: Error) => setSignInError(e.message));
  };

  return (
    <>
      <header>
        <div className="brand">
          <svg viewBox="0 0 40 40" width="34" height="34" aria-hidden="true">
            <rect width="40" height="40" rx="10" fill="var(--peri)" />
            <path d="M5 22 h8 l4 -11 l6 19 l4 -8 h8" fill="none" stroke="var(--cream)" strokeWidth="3" strokeLinejoin="round" />
          </svg>
          <h1>ShopPulse <span>operations</span></h1>
        </div>
        <nav aria-label="Screens">
          {(Object.keys(TABS) as Tab[]).map((t) => (
            <button key={t} aria-current={tab === t ? 'page' : undefined} onClick={() => { setTab(t); setWarehouse(null); }}>{TABS[t]}</button>
          ))}
        </nav>
        <span className="source">{source} · orders up to {data.meta[0].lastOrderDate}</span>
        {session && (user
          ? <span className="who">Signed in: saves go to Dev</span>
          : <button className="who" onClick={signIn}>Sign in to save</button>)}
        {signInError && <span className="toast" role="alert">Sign-in failed: {signInError}</span>}
      </header>
      <main>
        {tab === 'live' && (warehouse
          ? <WarehouseScene data={data} code={warehouse} onBack={() => setWarehouse(null)} />
          : <MapScene data={data} onOpen={setWarehouse} />)}
        {tab === 'risk' && <RiskScreen data={data} writeBack={writeBack} flags={flags} onFlag={(id, f) => setFlags((s) => ({ ...s, [id]: f }))} />}
        {tab === 'plan' && (
          <PlanScreen data={data} writeBack={writeBack} overrides={overrides} policies={policies}
            onOverride={(k, v) => setOverrides((s) => ({ ...s, [k]: v }))} onPolicy={(k, v) => setPolicies((s) => ({ ...s, [k]: v }))} />
        )}
      </main>
      <footer>
        Real marketplace data (Olist) relocated to Germany; warehouse and carrier events are simulated.
        {user ? ' Entries are saved to the Dev database.' : ' Write-back is in demo mode: nothing is saved.'}
      </footer>
    </>
  );
}
