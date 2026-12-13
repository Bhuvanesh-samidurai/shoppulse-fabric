import { useState } from 'react';
import { words } from './charts';
import { Robot } from './Robot';
import { num, pct, reducedMotion } from './ui';
import { groupSum, isDelayed, kpis } from '../data/metrics';
import { buckets, periodStart } from '../data/trend';
import type { AppData, Order } from '../data/types';

type Row = { label: string; value: number };
export type Answer = { text: string; chart?: { kind: 'bars' | 'line'; rows: Row[]; format: (v: number) => string; title: string } };

const eur = (v: number) => `€${num(v)}`;
const count = (v: number) => num(v);
const bars = (title: string, rows: Row[], format: (v: number) => string) => (rows.length ? { kind: 'bars' as const, title, rows, format } : undefined);

/** Ready-made questions answered from the filtered rows, each with a small chart. Not a language model. */
export const QUESTIONS: { q: string; a: (orders: Order[], data: AppData, lastDate: string) => Answer }[] = [
  {
    q: 'How are sales doing?',
    a: (o, _d, last) => {
      const k = kpis(o);
      // The same weeks as the chart on the overview: counted back from the last day.
      const rows = buckets(o, periodStart(o, 0, last), last, 7)
        .map((b) => ({ label: b.end, value: b.rows.reduce((n, r) => n + (r.gross ?? 0), 0) }));
      return {
        text: `${num(k.orders)} orders, €${num(k.sales)} gross, €${num(k.orderValue, 2)} per order.`,
        chart: rows.length > 1 ? { kind: 'line', title: 'Gross sales by week', rows, format: eur } : undefined,
      };
    },
  },
  {
    q: 'Which category sells most?',
    a: (o) => {
      const top = groupSum(o, (r) => r.category, (r) => r.gross ?? 0).slice(0, 5).map((g) => ({ label: words(g.label), value: g.value }));
      return { text: top.length ? `${top[0].label} leads with ${eur(top[0].value)}.` : 'No orders for these filters.', chart: bars('Top categories', top, eur) };
    },
  },
  {
    q: 'How many orders are delayed?',
    a: (o, _d, last) => {
      const late = o.filter((r) => isDelayed(r, last));
      const states = groupSum(late, (r) => r.region, () => 1).slice(0, 5);
      return {
        text: `${num(late.length)} delayed${states[0] ? `, most to ${states[0].label} (${num(states[0].value)})` : ''}.`,
        chart: bars('Delayed orders by state', states, count),
      };
    },
  },
  {
    q: 'Which warehouse is slowest to ship?',
    a: (o, d) => {
      const rows = d.warehouses
        .map((w) => ({ label: w.city, value: kpis(o.filter((r) => r.warehouse === w.code)).pickToShip }))
        .filter((r): r is Row => r.value !== null)
        .sort((a, b) => b.value - a.value);
      const hours = (v: number) => `${num(v, 1)} h`;
      return {
        text: rows.length ? `${rows[0].label}: ${hours(rows[0].value)} from pick to ship.` : 'No pick and ship times for these filters.',
        chart: bars('Pick to ship by warehouse', rows, hours),
      };
    },
  },
  {
    q: 'What should we reorder?',
    a: (_o, d) => {
      const due = d.reorder.filter((x) => x.recommendedQty > 0);
      const rows = d.warehouses.map((w) => ({ label: w.city, value: due.filter((x) => x.warehouse === w.code).length })).filter((r) => r.value);
      return {
        text: `${num(due.length)} warehouse and product pairs have a suggested order quantity. See Products & Inventory.`,
        chart: bars('Products to reorder', rows, count),
      };
    },
  },
  {
    q: 'Are customers happy?',
    a: (o) => {
      const k = kpis(o);
      const bad = o.filter((r) => r.sentiment === 'negative').length;
      const rows = [5, 4, 3, 2, 1].map((s) => ({ label: `${s} stars`, value: o.filter((r) => r.score === s).length }));
      return {
        text: `Average ${num(k.reviewScore, 2)} stars; ${num(bad)} reviews with negative text. Return rate ${pct(k.returnRate)}.`,
        chart: k.reviewScore === null ? undefined : bars('Reviews by score', rows, count),
      };
    },
  },
];

function Chart({ chart }: { chart: NonNullable<Answer['chart']> }) {
  const max = Math.max(...chart.rows.map((r) => r.value), 1e-9);
  if (chart.kind === 'line') {
    const x = (i: number) => (i * 240) / Math.max(1, chart.rows.length - 1);
    const line = chart.rows.map((r, i) => `${i ? 'L' : 'M'}${x(i)} ${62 - (r.value / max) * 56}`).join(' ');
    return (
      <figure className="chat-chart">
        <figcaption>{chart.title} · highest {chart.format(max)}</figcaption>
        <svg viewBox="0 0 240 66" role="img" aria-label={chart.title}>
          <path d={`${line} L240 66 L0 66 Z`} className="chat-area" />
          <path d={line} className="chat-line draw" pathLength="1" />
        </svg>
      </figure>
    );
  }
  return (
    <figure className="chat-chart">
      <figcaption>{chart.title}</figcaption>
      {chart.rows.map((r) => (
        <div key={r.label} className="chat-bar">
          <span>{r.label}</span>
          <span className="bar-track"><i style={{ width: `${(r.value / max) * 100}%` }} /></span>
          <b>{chart.format(r.value)}</b>
        </div>
      ))}
    </figure>
  );
}

export function Chat({ orders, data, lastDate }: { orders: Order[]; data: AppData; lastDate: string }) {
  const [open, setOpen] = useState(false);
  const [log, setLog] = useState<{ q: string; a: Answer | null }[]>([]);
  const ask = (i: number) => {
    const { q, a } = QUESTIONS[i];
    const answer = a(orders, data, lastDate);
    setLog((l) => [...l, { q, a: null }]);
    window.setTimeout(() => setLog((l) => l.map((m) => (m.a === null ? { ...m, a: answer } : m))), reducedMotion() ? 0 : 700);
  };
  const thinking = log.some((m) => m.a === null);
  if (!open) {
    return (
      <button className="chat-toggle" onClick={() => setOpen(true)}>
        <Robot size={54} /><span>Ask ShopPulse</span>
      </button>
    );
  }
  return (
    <aside className="chat card" aria-label="Guided questions">
      <div className="chat-head">
        <Robot size={48} thinking={thinking} />
        <div><h2>Ask ShopPulse</h2><span className="muted">Guided questions, not live AI</span></div>
        <button aria-label="Close" onClick={() => setOpen(false)}>✕</button>
      </div>
      <div className="chat-log" aria-live="polite" ref={(el) => el?.scrollTo(0, el.scrollHeight)}>
        <p className="bot">Pick a question. I answer from the app data, with your filters.</p>
        {log.map((m, i) => (
          <div key={i}>
            <p className="you">{m.q}</p>
            <div className="bot">
              {m.a ? <>{m.a.text}{m.a.chart && <Chart chart={m.a.chart} />}</> : <span className="typing"><i /><i /><i /></span>}
            </div>
          </div>
        ))}
      </div>
      <div className="chat-questions">
        {QUESTIONS.map((x, i) => <button key={x.q} onClick={() => ask(i)}>{x.q}</button>)}
      </div>
    </aside>
  );
}
