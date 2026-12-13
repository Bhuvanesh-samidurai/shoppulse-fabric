import { useState } from 'react';
import { Panel } from '../components/charts';
import { FlagChip, FlagDialog, type Flag } from '../components/FlagDialog';
import { num } from '../components/ui';
import { isDelayed, progress, STEPS } from '../data/metrics';
import { isoDate } from '../data/shape';
import type { AppData, Order } from '../data/types';
import type { WriteBack } from '../data/writeback';
import { MapScene } from '../scenes/MapScene';

const VIEWS = { delayed: 'Delayed', moving: 'In progress', all: 'All orders' } as const;
type View = keyof typeof VIEWS;
const DONE = ['delivered', 'canceled', 'returned', 'failed'];

export function TrackingScreen({ data, orders, lastDate, writeBack, flags, onFlag, onOpenWarehouse }: {
  data: AppData; orders: Order[]; lastDate: string; writeBack: WriteBack;
  flags: Record<string, Flag>; onFlag: (id: string, flag: Flag) => void; onOpenWarehouse: (code: string) => void;
}) {
  const [view, setView] = useState<View>('delayed');
  const [search, setSearch] = useState('');
  const [pickedId, setPicked] = useState('');
  const [flagging, setFlagging] = useState<Order | null>(null);
  const [message, setMessage] = useState('');
  const term = search.trim().toLowerCase();
  const rows = [...orders].reverse().filter((o) =>
    term ? o.id.startsWith(term) : view === 'all' || (view === 'delayed' ? isDelayed(o, lastDate) : !DONE.includes(o.status)));
  const picked = rows.find((o) => o.id === pickedId) ?? rows.find((o) => o.pickedTs) ?? rows[0];

  return (
    <div className="screen">
      <MapScene data={data} orders={orders} onOpen={onOpenWarehouse} />
      <Panel title="Order tracking">
        <div className="toolbar">
          {(Object.keys(VIEWS) as View[]).map((v) => (
            <button key={v} aria-pressed={view === v} onClick={() => { setView(v); setSearch(''); }}>{VIEWS[v]}</button>
          ))}
          <label>Find an order<input value={search} placeholder="first characters of the id" onChange={(e) => setSearch(e.target.value)} /></label>
          <span className="muted">{num(rows.length)} orders</span>
          {message && <span className="toast" role="status">{message}</span>}
        </div>
        {picked && (
          <div className="progress-card">
            <div className="toolbar">
              <strong>Order <code>{picked.id.slice(0, 8)}</code></strong>
              <span className="muted">{picked.warehouse} → {picked.region} · {picked.carrier === 'unknown' ? 'carrier not in the data' : picked.carrier} · promised {picked.promisedDateKey ? isoDate(picked.promisedDateKey) : 'n/a'}</span>
              {isDelayed(picked, lastDate) && <span className="band high">▼ Delayed</span>}
              {flags[picked.id]
                ? <FlagChip flag={flags[picked.id]} />
                : <button className="primary" onClick={() => { setFlagging(picked); setMessage(''); }}>Flag delay</button>}
            </div>
            <ol className="steps" key={picked.id}>
              {progress(picked).map((time, i) => (
                <li key={STEPS[i]} className={time ? 'reached' : ''} style={{ animationDelay: `${i * 0.18}s` }}>
                  <span className="step-dot">{time && <svg viewBox="0 0 24 24" width="16" height="16" aria-label="done"><path d="M5 13l4 4 10-11" /></svg>}</span>
                  <strong>{STEPS[i]}</strong>
                  <span className="muted">{time ? time.slice(0, 16).replace('T', ' ') : 'no record'}</span>
                </li>
              ))}
            </ol>
          </div>
        )}
        <div className="scroll">
          <table>
            <thead><tr><th>Order</th><th>Ordered</th><th>From</th><th>To</th><th>Status</th><th>Promised</th><th>Flag</th></tr></thead>
            <tbody>
              {rows.slice(0, 60).map((o) => (
                <tr key={o.id} className={picked?.id === o.id ? 'selected' : ''}>
                  <td><button className="link" onClick={() => setPicked(o.id)}><code>{o.id.slice(0, 8)}</code></button></td>
                  <td>{o.date}</td><td>{o.warehouse}</td><td>{o.region}</td><td>{o.status}</td>
                  <td>{o.promisedDateKey ? isoDate(o.promisedDateKey) : ''}{isDelayed(o, lastDate) && <span className="band high"> ▼ late</span>}</td>
                  <td>{flags[o.id] ? <FlagChip flag={flags[o.id]} /> : ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      {flagging && (
        <FlagDialog orderId={flagging.id} detail={`${flagging.region}, status ${flagging.status}`} writeBack={writeBack}
          onClose={() => setFlagging(null)}
          onDone={(flag, text) => { onFlag(flagging.id, flag); setMessage(text); setFlagging(null); }} />
      )}
    </div>
  );
}
