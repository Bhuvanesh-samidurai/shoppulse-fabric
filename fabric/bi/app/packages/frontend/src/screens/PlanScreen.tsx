import { useMemo, useState } from 'react';
import { words } from '../components/charts';
import { Tile } from '../components/hero';
import { num, Tip, usePlotSize, useProcessing } from '../components/ui';
import { productName, type Filters } from '../data/metrics';
import { categories, isoDate, mondayOf, orderQty, series, weeklyTotals } from '../data/shape';
import type { AppData, ForecastRow, ReorderRow } from '../data/types';
import type { WriteBack } from '../data/writeback';

export interface Override { qty: number; saved: boolean }
export interface Policy { reorderPoint: number; safetyStock: number; maxStock: number; saved: boolean }
export const overrideKey = (warehouse: string, category: string, week: string) => `${warehouse}|${category}|${week}`;

/** Daily forecast (one series) with hover; a dashed line shows a weekly override spread over its days. */
function ForecastChart({ rows, overrides }: { rows: ForecastRow[]; overrides: (number | null)[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const { ref, W, H } = usePlotSize(760, 340);
  const L = 40, B = 26, T = 10;
  const max = Math.max(0.3, ...rows.map((r) => r.finalQty), ...overrides.map((v) => v ?? 0)) * 1.15;
  const x = (i: number) => L + (i * (W - L - 12)) / Math.max(1, rows.length - 1);
  const y = (v: number) => H - B - (v / max) * (H - B - T);
  const line = rows.map((r, i) => `${i ? 'L' : 'M'}${x(i)} ${y(r.finalQty)}`).join(' ');
  return (
    <div className="plot" ref={ref}>
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label="Forecast units per day for the next 28 days"
      onMouseLeave={() => setHover(null)}
      onMouseMove={(e) => {
        const box = e.currentTarget.getBoundingClientRect();
        const i = Math.round((((e.clientX - box.left) / box.width) * W - L) / ((W - L - 12) / Math.max(1, rows.length - 1)));
        setHover(Math.min(rows.length - 1, Math.max(0, i)));
      }}>
      <defs>
        <linearGradient id="forecast-glow" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="var(--spark)" stopOpacity="0.45" />
          <stop offset="100%" stopColor="var(--spark)" stopOpacity="0" />
        </linearGradient>
      </defs>
      {[0, 0.5, 1].map((f) => (
        <g key={f}>
          <line x1={L} x2={W - 12} y1={y(max * f)} y2={y(max * f)} className="grid-line" />
          <text x={L - 6} y={y(max * f) + 4} textAnchor="end" className="axis">{num(max * f, max < 10 ? 1 : 0)}</text>
        </g>
      ))}
      {rows.map((r, i) => i % 7 === 0 && <text key={r.dateKey} x={x(i)} y={H - 6} textAnchor="middle" className="axis">{isoDate(r.dateKey).slice(5)}</text>)}
      <path d={`${line} L${x(rows.length - 1)} ${H - B} L${L} ${H - B} Z`} fill="url(#forecast-glow)" />
      <path key={line} d={line} className="forecast-line draw" pathLength="1" />
      {overrides.map((v, i) => v !== null && <line key={i} x1={x(i) - 8} x2={x(i) + 8} y1={y(v)} y2={y(v)} stroke="#D55E00" strokeWidth="3" />)}
      <g className="mark">
        <circle cx={x(rows.length - 1)} cy={y(rows[rows.length - 1].finalQty)} r="5" style={{ fill: 'var(--spark)' }} />
        <text x={x(rows.length - 1)} y={y(rows[rows.length - 1].finalQty) - 12} textAnchor="end">
          Last {num(rows[rows.length - 1].finalQty, 2)} units
        </text>
      </g>
      {hover !== null && rows[hover] && (
        <g>
          <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} className="grid-line" strokeDasharray="3 3" />
          <circle cx={x(hover)} cy={y(rows[hover].finalQty)} r="5" fill="var(--spark)" stroke="var(--card)" strokeWidth="2" />
        </g>
      )}
    </svg>
    {hover !== null && rows[hover] && (
      <Tip x={x(hover) / W} y={y(rows[hover].finalQty) / H} title={isoDate(rows[hover].dateKey)}
        value={`${num(rows[hover].finalQty, 1)} units${overrides[hover] !== null ? `, yours ${num(overrides[hover], 1)}` : ''}`} />
    )}
    </div>
  );
}

export function PlanScreen({ data, writeBack, overrides, policies, onOverride, onPolicy, filters, setFilters }: {
  data: AppData; writeBack: WriteBack; filters: Filters; setFilters: (f: Filters) => void;
  overrides: Record<string, Override>; policies: Record<string, Policy>;
  onOverride: (key: string, v: Override) => void; onPolicy: (key: string, v: Policy) => void;
}) {
  const warehouse = filters.warehouse || data.warehouses[0].code;
  const cats = useMemo(() => categories(data.forecast, warehouse), [data, warehouse]);
  const category = filters.category;
  const named = category ? words(category) : 'all categories';
  const rows = series(data.forecast, warehouse, category);
  const totals = weeklyTotals(rows);
  const [weekPick, setWeek] = useState('');
  const week = totals.find((w) => w.start === weekPick) ?? totals[0];
  const [qty, setQty] = useState('');
  const [reason, setReason] = useState('');
  const [editing, setEditing] = useState<ReorderRow | null>(null);
  const [levels, setLevels] = useState({ reorderPoint: 0, safetyStock: 0, maxStock: 0 });
  const [note, setNote] = useState('');
  const [message, setMessage] = useState('');
  const { run, overlay, busy } = useProcessing();
  const perDay = rows.map((r) => {
    const monday = mondayOf(isoDate(r.dateKey));
    const o = overrides[overrideKey(warehouse, category, monday)];
    const t = totals.find((w) => w.start === monday);
    return o && t ? o.qty / t.days : null;
  });
  const reorder = data.reorder.filter((r) => r.warehouse === warehouse && (!filters.category || r.category === filters.category)).slice(0, 12);
  const scored = rows[0]?.scoredAt.slice(0, 10) ?? 'n/a';

  const saveOverride = () => {
    setMessage('');
    const value = qty === '' ? NaN : Number(qty);
    run(
      ['Checking the input', `Comparing with the forecast of ${scored}`, 'Saving the override'],
      () => writeBack.forecastOverride({ category_code: category, warehouse_code: warehouse, week_start: week.start, override_qty: value, reason }),
      (result) => {
        onOverride(overrideKey(warehouse, category, week.start), { qty: value, saved: result.saved });
        const change = week.qty ? (value / week.qty - 1) * 100 : 0;
        setMessage(`Week of ${week.start}: your ${num(value)} units against ${num(week.qty, 1)} forecast (${change >= 0 ? '+' : ''}${change.toFixed(0)}%). ${result.message}`);
        setQty('');
        setReason('');
      },
      (e) => setMessage(e.message),
    );
  };

  const savePolicy = (row: ReorderRow) => {
    setMessage('');
    run(
      ['Checking the levels', 'Applying the reorder rule to current stock', 'Saving the policy'],
      () => writeBack.reorderPolicy({ warehouse_code: row.warehouse, material_id: row.productId, reorder_point: levels.reorderPoint, safety_stock: levels.safetyStock, max_stock: levels.maxStock, note: note.trim() || null }),
      (result) => {
        onPolicy(`${row.warehouse}|${row.productId}`, { ...levels, saved: result.saved });
        setMessage(`With your levels the rule orders ${num(orderQty(row, levels.reorderPoint, levels.maxStock))} units. ${result.message}`);
        setEditing(null);
        setNote('');
      },
      (e) => setMessage(e.message),
    );
  };

  const due = data.reorder.filter((r) => r.warehouse === warehouse && (!filters.category || r.category === filters.category) && r.recommendedQty > 0);
  const stockState = (onHand: number, point: number) => (onHand < point ? 'low' : onHand === point ? 'at' : 'ok');
  return (
    <div className="screen">
      <div className="toolbar controls">
        <label>Warehouse
          <select value={warehouse} onChange={(e) => { setFilters({ ...filters, warehouse: e.target.value }); setMessage(''); }}>
            {data.warehouses.map((w) => <option key={w.code} value={w.code}>{w.name}</option>)}
          </select>
        </label>
        <label>Category
          <select value={category} onChange={(e) => { setFilters({ ...filters, category: e.target.value }); setMessage(''); }}>
            <option value="">All categories</option>
            {(category && !cats.includes(category) ? [category, ...cats] : cats).map((c) => <option key={c} value={c}>{words(c)}</option>)}
          </select>
        </label>
        {message && <span className="toast" role="status">{message}</span>}
      </div>

      <div className="tiles">
        <Tile icon="box" label="Forecast, next 28 days" value={num(rows.reduce((n, r) => n + r.finalQty, 0), 1)} note={`units of ${named}`} />
        <Tile icon="cart" label="Products to reorder" value={num(due.length)} note="in this warehouse" />
        <Tile icon="truck" label="Units to order" value={num(due.reduce((n, r) => n + r.recommendedQty, 0))} note="suggested by the rule" />
        <Tile icon="tag" label="Stock units, whole warehouse" value={num(data.warehouses.find((w) => w.code === warehouse)!.stock_on_hand)} note="latest snapshot" />
      </div>

      <div className="hero-grid">
        <section className="card hero forecast">
          <div className="panel-head">
            <h2>Units forecast per day</h2>
            <span className="muted"><span className="swatch" style={{ background: 'var(--spark)' }} />Forecast <span className="swatch" style={{ background: '#D55E00' }} />Your override</span>
          </div>
          {rows.length ? <ForecastChart rows={rows} overrides={perDay} /> : <p className="muted">No forecast for {named} in this warehouse.</p>}
          <div className="weeks">
            {totals.map((w) => {
              const o = overrides[overrideKey(warehouse, category, w.start)];
              return (
                <button key={w.start} className={week?.start === w.start ? 'week on' : 'week'} onClick={() => setWeek(w.start)}>
                  <span className="muted">{w.start.slice(5)} · {w.days} d</span>
                  <strong>{num(w.qty, 1)}</strong>
                  <span className="muted">{o ? `yours ${num(o.qty)}${o.saved ? '' : ' (demo)'}` : 'forecast'}</span>
                </button>
              );
            })}
          </div>
        </section>
        {category && week ? (
        <form className="card override" onSubmit={(e) => { e.preventDefault(); saveOverride(); }}>
          <h2>Know better than the forecast?</h2>
          <p className="explain">
            The forecast expects <strong>{num(week?.qty ?? 0, 1)} units</strong> of {words(category)} in the week of {week?.start}.
            Expecting more or less, say a promotion? Enter your number; it shows as orange dashes.
          </p>
          <label>Week
            <select value={week?.start} onChange={(e) => setWeek(e.target.value)}>
              {totals.map((w) => <option key={w.start}>{w.start}</option>)}
            </select>
          </label>
          <label>Units you expect to sell that week<input type="number" min="0" step="1" required value={qty} onChange={(e) => setQty(e.target.value)} /></label>
          <label>Why?<input required maxLength={400} placeholder="for example: weekend promotion" value={reason} onChange={(e) => setReason(e.target.value)} /></label>
          <div className="versus">
            <span><span className="muted">Forecast</span><strong>{num(week?.qty ?? 0, 1)}</strong></span>
            <span><span className="muted">Your number</span><strong>{qty === '' ? '–' : num(Number(qty))}</strong></span>
            <span><span className="muted">Difference</span><strong>{qty === '' || !week?.qty ? '–' : `${Number(qty) >= week.qty ? '+' : ''}${num((Number(qty) / week.qty - 1) * 100)}%`}</strong></span>
          </div>
          <button type="submit" className="primary" disabled={busy}>Apply my number</button>
          <p className="muted">Recorded next to the forecast; stock suggestions do not change. Batch of {scored}.</p>
          {!editing && overlay}
        </form>
        ) : (
        <div className="card override">
          <h2>Know better than the forecast?</h2>
          <p className="explain">Your own number is entered for one category. Pick one to start:</p>
          {cats.slice(0, 7).map((c) => (
            <button key={c} className="pick" onClick={() => setFilters({ ...filters, category: c })}>
              <span>{productName(c)}</span>
              <strong>{num(series(data.forecast, warehouse, c).reduce((n, r) => n + r.finalQty, 0), 1)} units</strong>
            </button>
          ))}
          <p className="muted">Forecast for the next 28 days.</p>
        </div>
        )}
      </div>

      <section className="card">
        <h2>Reorder list</h2>
        <p className="muted">The source data has no product names, so a product is named by its category.</p>
        {!reorder.length && <p className="muted">No reorder suggestion for this warehouse and category.</p>}
        <table>
          <thead><tr><th>Product ID</th><th>Product name</th><th>Stock against reorder point</th><th className="n">Safety</th><th className="n">Max</th><th className="n">To order</th><th>Policy</th></tr></thead>
          <tbody>
            {reorder.map((r) => {
              const p = policies[`${r.warehouse}|${r.productId}`];
              const max = p?.maxStock ?? r.maxStock ?? r.reorderPoint;
              const point = p?.reorderPoint ?? r.reorderPoint;
              const state = stockState(r.onHand, point);
              return (
                <tr key={r.productId} className={p ? 'flagged' : ''}>
                  <td><code>{r.productId.slice(0, 8)}</code></td><td>{productName(r.category)}</td>
                  <td>
                    <span className="meter" aria-hidden="true"><i className={state} style={{ width: `${Math.min(100, (r.onHand / Math.max(1, max)) * 100)}%` }} /></span>
                    <span className={`pill-state ${state}`}>{state === 'low' ? '▼ below' : state === 'at' ? '◆ at point' : '● enough'}</span>
                    {' '}{r.onHand} / {point}
                  </td>
                  <td className="n">{p?.safetyStock ?? r.safetyStock}</td><td className="n">{max}</td>
                  <td className="n"><strong>{p ? orderQty(r, p.reorderPoint, p.maxStock) : r.recommendedQty}</strong></td>
                  <td>
                    <button onClick={() => { setEditing(r); setLevels({ reorderPoint: point, safetyStock: p?.safetyStock ?? r.safetyStock, maxStock: max }); setMessage(''); }}>
                      {p ? `yours${p.saved ? '' : ' (demo)'}` : 'Set'}
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>
      {editing && (
        <div className="modal" role="dialog" aria-modal="true" aria-label="Set reorder policy">
          <form className="card" onSubmit={(e) => { e.preventDefault(); savePolicy(editing); }}>
            <h2>When to reorder <code>{editing.productId.slice(0, 8)}</code></h2>
            <p className="explain">{productName(editing.category)}: <strong>{editing.onHand} on the shelf</strong> now. Set the rule that decides when to order more, and how much.</p>
            {([
              ['safetyStock', 'Safety stock', 'Buffer for surprises. The reorder point cannot be lower than this'],
              ['reorderPoint', 'Reorder point', 'Order when the shelf falls to this number'],
              ['maxStock', 'Max stock', 'Fill the shelf back up to this number'],
            ] as const).map(([key, label, hint]) => (
              <label key={key}>{label}<span className="hint">{hint}</span>
                <input type="number" min="0" step="1" required value={levels[key]} onChange={(e) => setLevels({ ...levels, [key]: Number(e.target.value) })} />
              </label>
            ))}
            <p className="result" aria-live="polite">
              {orderQty(editing, levels.reorderPoint, levels.maxStock) > 0
                ? `Result: order ${num(orderQty(editing, levels.reorderPoint, levels.maxStock))} ${orderQty(editing, levels.reorderPoint, levels.maxStock) === 1 ? 'unit' : 'units'} now.`
                : 'Result: nothing to order now.'}
            </p>
            <label>Note<input maxLength={400} value={note} onChange={(e) => setNote(e.target.value)} /></label>
            <div className="toolbar">
              <button type="submit" className="primary" disabled={busy}>Apply policy</button>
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
