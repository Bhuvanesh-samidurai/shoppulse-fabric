import { useState } from 'react';
import { FlagChip, FlagDialog, type Flag } from '../components/FlagDialog';
import { Agent, num, pct, Stat } from '../components/ui';
import { isoDate } from '../data/shape';
import type { AppData, RiskOrder } from '../data/types';
import type { WriteBack } from '../data/writeback';

const BAND = { high: '▲ High', medium: '◆ Medium', low: '● Low' } as const;
/** Plain words for the model's top factor, the same as the measure `Main Risk Factor` in sm_shoppulse. */
const FACTORS: Record<string, string> = {
  promised_days: 'Short promised delivery window', handling_hours: 'Long wait before handover',
  pick_to_ship_hours: 'Slow pick to ship', category_en: 'Product category', freight: 'High freight cost',
  wh_orders_48h: 'Busy warehouse (orders in 48 h)', seller_prior_n: 'Seller history',
  dist_wh_km: 'Distance from warehouse', dist_seller_km: 'Distance from seller', volume_cm3: 'Parcel size',
};
export const factor = (f: string | null) => (f ? FACTORS[f] ?? f.replaceAll('_', ' ') : '');

export function RiskScreen({ data, writeBack, flags, onFlag }: {
  data: AppData; writeBack: WriteBack; flags: Record<string, Flag>; onFlag: (id: string, flag: Flag) => void;
}) {
  const [warehouse, setWarehouse] = useState('all');
  const [editing, setEditing] = useState<RiskOrder | null>(null);
  const [message, setMessage] = useState('');
  const rows = data.riskOrders.filter((r) => warehouse === 'all' || r.warehouse === warehouse);
  const scored = data.riskOrders[0]?.scoredAt.slice(0, 10) ?? 'n/a';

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
                    ? <FlagChip flag={flags[r.orderId]} />
                    : <button onClick={() => { setEditing(r); setMessage(''); }}>Flag</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      {editing && (
        <FlagDialog orderId={editing.orderId} detail={`${editing.region}, late chance ${pct(editing.lateProbability)}`} writeBack={writeBack}
          onClose={() => setEditing(null)}
          onDone={(flag, text) => { onFlag(editing.orderId, flag); setMessage(text); setEditing(null); }} />
      )}
    </div>
  );
}
