import { Fragment, useState } from 'react';
import { Panel } from '../components/charts';
import { FlagChip, FlagDialog, type Flag } from '../components/FlagDialog';
import { num } from '../components/ui';
import { daysLate, isDelayed, productName, progress, STEPS } from '../data/metrics';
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
  const late = (o: Order) => daysLate(o, lastDate) ?? -1;
  // Priority: the longest delays first, then the newest orders.
  const rows = [...orders].reverse().filter((o) =>
    term ? o.id.startsWith(term) : view === 'all' || (view === 'delayed' ? isDelayed(o, lastDate) : !DONE.includes(o.status)))
    .sort((a, b) => late(b) - late(a));
  const shown = rows.slice(0, 60);
  const picked = shown.find((o) => o.id === pickedId) ?? shown[0];

  return (
    <div className="screen">
      <MapScene data={data} orders={orders} onOpen={onOpenWarehouse} />
      <Panel title="Order tracking">
        <div className="toolbar">
          {(Object.keys(VIEWS) as View[]).map((v) => (
            <button key={v} aria-pressed={view === v} onClick={() => { setView(v); setSearch(''); }}>{VIEWS[v]}</button>
          ))}
          <label>Find an order<input value={search} placeholder="first characters of the id" onChange={(e) => setSearch(e.target.value)} /></label>
          <span className="muted">{num(rows.length)} orders, longest delay first</span>
          {message && <span className="toast" role="status">{message}</span>}
        </div>
        <div className="scroll orders">
          <table>
            <thead><tr><th>Order</th><th>Product</th><th>Ordered</th><th>From</th><th>To</th><th>Status</th><th>Promised</th><th className="n">Days late</th><th>Flag</th></tr></thead>
            <tbody>
              {shown.map((o) => (
                <Fragment key={o.id}>
                  <tr className={picked?.id === o.id ? 'selected' : ''} onClick={() => setPicked(o.id)}>
                    <td><button className="link" aria-expanded={picked?.id === o.id} onClick={() => setPicked(o.id)}><code>{o.id.slice(0, 8)}</code></button></td>
                    <td>{productName(o.category)}</td>
                    <td>{o.date}</td><td>{o.warehouse}</td><td>{o.region}</td><td>{o.status}</td>
                    <td>{o.promisedDateKey ? isoDate(o.promisedDateKey) : 'n/a'}</td>
                    <td className="n">{daysLate(o, lastDate) === null ? '–' : <span className="band high">▼ {num(daysLate(o, lastDate)!)}</span>}</td>
                    <td>
                      {flags[o.id]
                        ? <FlagChip flag={flags[o.id]} />
                        : <button onClick={(e) => { e.stopPropagation(); setFlagging(o); setMessage(''); }}>Flag</button>}
                    </td>
                  </tr>
                  {picked?.id === o.id && (
                    <tr className="detail">
                      <td colSpan={9}>
                        <ol className="steps">
                          {progress(o).map((time, i) => (
                            <li key={STEPS[i]} className={time ? 'reached' : ''} style={{ animationDelay: `${i * 0.18}s` }}>
                              <span className="step-dot">{time && <svg viewBox="0 0 24 24" width="16" height="16" aria-label="done"><path d="M5 13l4 4 10-11" /></svg>}</span>
                              <strong>{STEPS[i]}</strong>
                              <span className="muted">{time ? time.slice(0, 16).replace('T', ' ') : 'no record'}</span>
                            </li>
                          ))}
                        </ol>
                      </td>
                    </tr>
                  )}
                </Fragment>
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
