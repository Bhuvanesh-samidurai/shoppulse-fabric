import { useState } from 'react';
import { Agent, num, pct, Stat, useProcessing } from '../components/ui';
import { isoDate } from '../data/shape';
import type { AppData, RiskOrder } from '../data/types';
import { FLAG_TYPES, type FlagType, type WriteBack } from '../data/writeback';

const BAND = { high: '▲ High', medium: '◆ Medium', low: '● Low' } as const;
/** Plain words for the model's top factor, the same as the measure `Main Risk Factor` in sm_shoppulse. */
const FACTORS: Record<string, string> = {
  promised_days: 'Short promised delivery window', handling_hours: 'Long wait before handover',
  pick_to_ship_hours: 'Slow pick to ship', category_en: 'Product category', freight: 'High freight cost',
  wh_orders_48h: 'Busy warehouse (orders in 48 h)', seller_prior_n: 'Seller history',
  dist_wh_km: 'Distance from warehouse', dist_seller_km: 'Distance from seller', volume_cm3: 'Parcel size',
};
export const factor = (f: string | null) => (f ? FACTORS[f] ?? f.replaceAll('_', ' ') : '');
export const flagLabel = (f: string) => f.replace('_', ' ').toLowerCase();

export interface Flag { type: FlagType; comment: string; saved: boolean }

export function RiskScreen({ data, writeBack, flags, onFlag }: {
  data: AppData; writeBack: WriteBack; flags: Record<string, Flag>; onFlag: (id: string, flag: Flag) => void;
}) {
  const [warehouse, setWarehouse] = useState('all');
  const [editing, setEditing] = useState<RiskOrder | null>(null);
  const [type, setType] = useState<FlagType>('INVESTIGATE');
  const [comment, setComment] = useState('');
  const [message, setMessage] = useState('');
  const { run, overlay, busy } = useProcessing();
  const rows = data.riskOrders.filter((r) => warehouse === 'all' || r.warehouse === warehouse);
  const scored = data.riskOrders[0]?.scoredAt.slice(0, 10) ?? 'n/a';

  const submit = (order: RiskOrder) => {
    setMessage('');
    run(
      ['Checking the input', `Reading the batch score of ${scored}`, 'Saving the flag'],
      () => writeBack.deliveryFlag({ order_id: order.orderId, flag_type: type, comment: comment.trim() || null }),
      (result) => {
        onFlag(order.orderId, { type, comment: comment.trim(), saved: result.saved });
        setMessage(result.message);
        setEditing(null);
        setComment('');
      },
      (e) => setMessage(e.message),
    );
  };

  return (
    <div className="screen">
      <div className="row">
        <section className="card stats">
          <Stat label="Open orders scored" value={num(rows.length)} />
          <Stat label="High risk" value={num(rows.filter((r) => r.riskBand === 'high').length)} />
          <Stat label="Medium risk" value={num(rows.filter((r) => r.riskBand === 'medium').length)} />
          <Stat label="Flagged now" value={num(rows.filter((r) => flags[r.orderId]).length)} />
        </section>
        <Agent name="Risk helper">
          Scores come from the last batch run on {scored}, not from anything you type. About 7 weeks of orders: treat
          the bands as a rough first look.
        </Agent>
      </div>
      <section className="card">
        <div className="toolbar">
          <label>Warehouse
            <select value={warehouse} onChange={(e) => setWarehouse(e.target.value)}>
              <option value="all">All warehouses</option>
              {data.warehouses.map((w) => <option key={w.code} value={w.code}>{w.name}</option>)}
            </select>
          </label>
          {message && <span className="toast" role="status">{message}</span>}
        </div>
        <table>
          <thead>
            <tr><th>Order</th><th>Status</th><th>From</th><th>To</th><th>Promised</th><th>Late chance</th><th>Risk</th><th>Main factor</th><th>Flag</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.orderId} className={flags[r.orderId] ? 'flagged' : ''}>
                <td><code>{r.orderId.slice(0, 8)}</code></td>
                <td>{r.status}</td>
                <td>{r.warehouse}</td>
                <td>{r.region}</td>
                <td>{isoDate(r.promisedDateKey)}</td>
                <td>
                  <span className="bar" aria-hidden="true"><i style={{ width: `${Math.round(r.lateProbability * 100)}%` }} /></span>
                  {pct(r.lateProbability)}
                </td>
                <td><span className={`band ${r.riskBand}`}>{BAND[r.riskBand]}</span></td>
                <td>{factor(r.topFactor)}</td>
                <td>
                  {flags[r.orderId]
                    ? <span className="chip" title={flags[r.orderId].comment}>⚑ {flagLabel(flags[r.orderId].type)}{flags[r.orderId].saved ? '' : ' (demo)'}</span>
                    : <button onClick={() => { setEditing(r); setMessage(''); }}>Flag</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      {editing && (
        <div className="modal" role="dialog" aria-modal="true" aria-label={`Flag order ${editing.orderId.slice(0, 8)}`}>
          <form className="card" onSubmit={(e) => { e.preventDefault(); submit(editing); }}>
            <h2>Flag order <code>{editing.orderId.slice(0, 8)}</code></h2>
            <p className="muted">{editing.region}, late chance {pct(editing.lateProbability)}</p>
            <label>Flag type
              <select value={type} onChange={(e) => setType(e.target.value as FlagType)}>
                {FLAG_TYPES.map((f) => <option key={f} value={f}>{flagLabel(f)}</option>)}
              </select>
            </label>
            <label>Comment
              <input value={comment} maxLength={400} onChange={(e) => setComment(e.target.value)} />
            </label>
            <div className="toolbar">
              <button type="submit" className="primary" disabled={busy}>Add flag</button>
              <button type="button" onClick={() => setEditing(null)} disabled={busy}>Cancel</button>
            </div>
            {message && <p className="toast" role="alert">{message}</p>}
            {overlay}
          </form>
        </div>
      )}
    </div>
  );
}
