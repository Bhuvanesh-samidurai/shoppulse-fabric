import { useState } from 'react';
import { words } from './charts';
import { num, pct, reducedMotion } from './ui';
import { groupSum, isDelayed, kpis } from '../data/metrics';
import type { AppData, Order } from '../data/types';

/** Ready-made questions answered from the filtered rows. Not a language model. */
export const QUESTIONS: { q: string; a: (orders: Order[], data: AppData, lastDate: string) => string }[] = [
  {
    q: 'How are sales doing?',
    a: (o) => {
      const k = kpis(o);
      return `${num(k.orders)} orders, €${num(k.sales)} gross, €${num(k.orderValue, 2)} per order.`;
    },
  },
  {
    q: 'Which category sells most?',
    a: (o) => groupSum(o, (r) => r.category, (r) => r.gross ?? 0).slice(0, 3).map((g) => `${words(g.label)} €${num(g.value)}`).join(', ') || 'No orders for these filters.',
  },
  {
    q: 'How many orders are delayed?',
    a: (o, _d, last) => {
      const late = o.filter((r) => isDelayed(r, last));
      const top = groupSum(late, (r) => r.region, () => 1)[0];
      return `${num(late.length)} delayed${top ? `, most to ${top.label} (${num(top.value)})` : ''}.`;
    },
  },
  {
    q: 'Which warehouse is slowest to ship?',
    a: (o, d) => {
      const rows = d.warehouses
        .map((w) => ({ name: w.name, hours: kpis(o.filter((r) => r.warehouse === w.code)).pickToShip }))
        .filter((r) => r.hours !== null)
        .sort((a, b) => b.hours! - a.hours!);
      return rows.length ? `${rows[0].name}: ${num(rows[0].hours, 1)} h from pick to ship.` : 'No pick and ship times for these filters.';
    },
  },
  {
    q: 'What should we reorder?',
    a: (_o, d) => `${num(d.reorder.filter((x) => x.recommendedQty > 0).length)} warehouse and product pairs have a suggested order quantity. See Products & Inventory.`,
  },
  {
    q: 'Are customers happy?',
    a: (o) => {
      const k = kpis(o);
      const bad = o.filter((r) => r.sentiment === 'negative').length;
      return `Average ${num(k.reviewScore, 2)} stars; ${num(bad)} reviews with negative text. Return rate ${pct(k.returnRate)}.`;
    },
  },
];

export function Chat({ orders, data, lastDate }: { orders: Order[]; data: AppData; lastDate: string }) {
  const [open, setOpen] = useState(false);
  const [log, setLog] = useState<{ q: string; a: string | null }[]>([]);
  const ask = (i: number) => {
    const { q, a } = QUESTIONS[i];
    const answer = a(orders, data, lastDate);
    setLog((l) => [...l, { q, a: null }]);
    window.setTimeout(() => setLog((l) => l.map((m) => (m.a === null ? { ...m, a: answer } : m))), reducedMotion() ? 0 : 700);
  };
  if (!open) return <button className="chat-toggle primary" onClick={() => setOpen(true)}>💬 Ask ShopPulse</button>;
  return (
    <aside className="chat card" aria-label="Guided questions">
      <div className="panel-head">
        <div><h2>Ask ShopPulse</h2><span className="muted">Guided questions, not live AI</span></div>
        <button aria-label="Close" onClick={() => setOpen(false)}>✕</button>
      </div>
      <div className="chat-log" aria-live="polite" ref={(el) => el?.scrollTo(0, el.scrollHeight)}>
        <p className="bot">Pick a question. I answer from the app data, with your filters.</p>
        {log.map((m, i) => (
          <div key={i}>
            <p className="you">{m.q}</p>
            <p className="bot">{m.a ?? <span className="typing"><i /><i /><i /></span>}</p>
          </div>
        ))}
      </div>
      <div className="chat-questions">
        {QUESTIONS.map((x, i) => <button key={x.q} onClick={() => ask(i)}>{x.q}</button>)}
      </div>
    </aside>
  );
}
