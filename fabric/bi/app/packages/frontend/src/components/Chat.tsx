import { useState } from 'react';
import { words } from './charts';
import { Robot } from './Robot';
import { num, pct, reducedMotion } from './ui';
import { parse, type Topic } from '../data/ask';
import { groupSum, isDelayed, kpis, productName, select, type Filters } from '../data/metrics';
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

const READY: Partial<Record<Topic, number>> = { sales: 0, category: 1, delayed: 2, slow: 3, reorder: 4, happy: 5 };
const HELP = 'I can answer on sales, orders, categories, states, delays, late risk, on-time delivery, returns, reviews, stock, reorder and forecast. Add a warehouse, state, category or period, for example "late orders in Hamburg last month".';

/** A typed question, read by rules; what it names overrides the page filters. */
export function answer(question: string, data: AppData, page: Filters, lastDate: string): Answer {
  const { topic, why, filters } = parse(question, data);
  if (topic === 'unknown') return { text: `I did not understand that. ${HELP}` };
  if (topic === 'missing') return { text: 'That is not in the data: there is no cost, profit, target or marketing information.' };
  const f = { ...page, ...filters };
  const orders = select(data.orders, f, lastDate).current;
  const mine = <T extends { warehouse: string; category?: string }>(rows: T[]) =>
    rows.filter((r) => (!f.warehouse || r.warehouse === f.warehouse) && (!f.category || r.category === undefined || r.category === f.category));
  const scoped: AppData = { ...data, reorder: mine(data.reorder), forecast: mine(data.forecast) };
  const city = data.warehouses.find((w) => w.code === f.warehouse)?.name.replace('Fulfilment ', '');
  const scope = [city && `${city} warehouse`, f.region && `orders to ${f.region}`, f.category && productName(f.category),
    f.days ? `last ${f.days} days` : 'all data'].filter(Boolean).join(', ');
  const byWarehouse = (value: (code: string) => number) => data.warehouses
    .filter((w) => !f.warehouse || w.code === f.warehouse).map((w) => ({ label: w.city, value: value(w.code) }));

  const ready = READY[topic];
  let result: Answer;
  if (ready !== undefined) result = QUESTIONS[ready].a(orders, scoped, lastDate);
  else if (topic === 'ontime') {
    const rate = kpis(orders).onTime;
    result = { text: rate === null ? 'No delivered orders for this.' : `${pct(rate)} of delivered orders arrived on time.`,
      chart: rate === null ? undefined : bars('On time by warehouse', byWarehouse((c) => kpis(orders.filter((o) => o.warehouse === c)).onTime ?? 0), pct) };
  } else if (topic === 'returns') {
    const k = kpis(orders);
    result = { text: `Return rate ${pct(k.returnRate)}, refunds ${eur(k.refunds)}.`,
      chart: bars('Refunds by warehouse', byWarehouse((c) => kpis(orders.filter((o) => o.warehouse === c)).refunds), eur) };
  } else if (topic === 'states') {
    const top = groupSum(orders, (o) => o.region, (o) => o.gross ?? 0).slice(0, 5);
    result = { text: top.length ? `${top[0].label} buys most: ${eur(top[0].value)}.` : 'No orders for this.', chart: bars('Sales by state', top, eur) };
  } else if (topic === 'stock') {
    const rows = byWarehouse((c) => data.warehouses.find((w) => w.code === c)?.stock_on_hand ?? 0);
    result = { text: `${count(rows.reduce((n, r) => n + r.value, 0))} units in stock in the latest snapshot (whole warehouse, all categories).`,
      chart: bars('Stock units', rows, count) };
  } else if (topic === 'risk') {
    const open = mine(data.riskOrders).filter((r) => !f.region || r.region === f.region);
    const rows = (['high', 'medium', 'low'] as const).map((b) => ({ label: `${b} risk`, value: open.filter((r) => r.riskBand === b).length }));
    result = { text: `${count(open.length)} open orders are scored for late risk, ${count(rows[0].value)} of them high.`,
      chart: open.length ? bars('Open orders by risk', rows, count) : undefined };
  } else {
    const total = scoped.forecast.reduce((n, r) => n + r.finalQty, 0);
    const top = groupSum(scoped.forecast as never, (r) => (r as unknown as { category: string }).category,
      (r) => (r as unknown as { finalQty: number }).finalQty).slice(0, 5).map((g) => ({ label: productName(g.label), value: g.value }));
    result = { text: `About ${num(total, 0)} units are expected in the next 28 days.`, chart: bars('Forecast units by category', top, (v) => num(v, 1)) };
  }
  // Forecast, stock, reorder and risk describe today or the future: the period does not narrow them.
  const now = ['forecast', 'stock', 'reorder', 'risk'].includes(topic);
  const prefix = why ? 'I can show the figures, not the reasons. ' : '';
  const about = (now ? scope.replace(/(, )?(last \d+ days|all data)$/, '') : scope) || 'all warehouses';
  return { ...result, text: `${prefix}${about.charAt(0).toUpperCase()}${about.slice(1)}: ${result.text}` };
}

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

export function Chat({ data, filters, lastDate }: { data: AppData; filters: Filters; lastDate: string }) {
  const [open, setOpen] = useState(false);
  const [log, setLog] = useState<{ q: string; a: Answer | null }[]>([]);
  const [typed, setTyped] = useState('');
  const show = (q: string, a: Answer) => {
    setLog((l) => [...l, { q, a: null }]);
    window.setTimeout(() => setLog((l) => l.map((m) => (m.a === null ? { ...m, a } : m))), reducedMotion() ? 0 : 700);
  };
  const ask = (i: number) => {
    const { q, a } = QUESTIONS[i];
    const orders = select(data.orders, filters, lastDate).current;
    const reorder = data.reorder.filter((r) => (!filters.warehouse || r.warehouse === filters.warehouse) && (!filters.category || r.category === filters.category));
    show(q, a(orders, { ...data, reorder }, lastDate));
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
        <div><h2>Ask ShopPulse</h2><span className="muted">Answers by rules from the app data, not a language model</span></div>
        <button aria-label="Close" onClick={() => setOpen(false)}>✕</button>
      </div>
      <div className="chat-log" aria-live="polite" ref={(el) => el?.scrollTo(0, el.scrollHeight)}>
        <p className="bot">Type a question or pick one. I use your filters unless you name something else.</p>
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
      <form className="chat-input" onSubmit={(e) => {
        e.preventDefault();
        const q = typed.trim();
        if (!q || thinking) return;
        show(q, answer(q, data, filters, lastDate));
        setTyped('');
      }}>
        <input aria-label="Your question" placeholder="Ask, e.g. late orders in Hamburg" maxLength={200} value={typed} onChange={(e) => setTyped(e.target.value)} />
        <button type="submit" className="primary" disabled={!typed.trim() || thinking}>Ask</button>
      </form>
    </aside>
  );
}
