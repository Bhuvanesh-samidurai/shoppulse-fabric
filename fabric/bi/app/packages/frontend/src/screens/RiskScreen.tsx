import { useState } from 'react';
import { FlagChip, FlagDialog, type Flag } from '../components/FlagDialog';
import { BarList, Panel } from '../components/charts';
import { Agent, num, pct } from '../components/ui';
import { productName } from '../data/metrics';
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
  const [editing, setEditing] = useState<RiskOrder | null>(null);
  const [message, setMessage] = useState('');
  const rows = [...data.riskOrders].sort((a, b) => b.lateProbability - a.lateProbability);
  const names = new Map(data.orders.map((o) => [o.id, productName(o.category)]));
  const scored = data.riskOrders[0]?.scoredAt.slice(0, 10) ?? 'n/a';

  return (
    <div className="screen">
      <div className="row">
        <Panel title="Late risk of open orders" note={`${num(rows.length)} scored in your filters, batch of ${scored}.`}>
          <BarList rows={(['high', 'medium', 'low'] as const).map((band) => ({ label: BAND[band], value: rows.filter((r) => r.riskBand === band).length }))} format={(v) => num(v)} />
        </Panel>
        <Panel title="Main reason for the risk" note="The model's top factor per order.">
          <BarList rows={[...new Set(rows.map((r) => factor(r.topFactor)))].filter(Boolean)
            .map((label) => ({ label, value: rows.filter((r) => factor(r.topFactor) === label).length }))
            .sort((a, b) => b.value - a.value)} format={(v) => num(v)} limit={5} />
        </Panel>
        <Agent name="Risk helper">
          Scores come from the last batch run, not from anything you type. About 7 weeks of orders: treat the bands as a
          rough first look.
        </Agent>
      </div>
      <section className="card">
        <div className="toolbar">
          <span className="muted">{num(rows.length)} open orders in your filters</span>
          {message && <span className="toast" role="status">{message}</span>}
        </div>
        <table>
          <thead>
            <tr><th>Order</th><th>Product</th><th>Status</th><th>From</th><th>To</th><th>Promised</th><th>Late chance</th><th>Risk</th><th>Main factor</th><th>Flag</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.orderId} className={flags[r.orderId] ? 'flagged' : ''}>
                <td><code>{r.orderId.slice(0, 8)}</code></td>
                <td>{names.get(r.orderId) ?? 'n/a'}</td>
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
