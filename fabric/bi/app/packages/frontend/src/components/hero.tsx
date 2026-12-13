import { useState } from 'react';
import { words } from './charts';
import { num } from './ui';
import { addDays } from '../data/metrics';
import { buckets, compare, periodStart, type Measure } from '../data/trend';
import type { Order } from '../data/types';

export const euro = (v: number) => `€${num(v)}`;
const short = (v: number) => (v >= 1000 ? `€${num(v / 1000, 1)}K` : `€${num(v)}`);
const day = (d: string) => new Date(`${d}T00:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });

/** Smooth line through the points that never rises above or dips below them (monotone cubic). */
function smooth(pts: [number, number][]): string {
  const slope = pts.slice(1).map((p, i) => (p[1] - pts[i][1]) / (p[0] - pts[i][0]));
  const m = pts.map((_, i) => {
    if (i === 0) return slope[0] ?? 0;
    if (i === pts.length - 1) return slope[i - 1];
    return slope[i - 1] * slope[i] <= 0 ? 0 : (2 * slope[i - 1] * slope[i]) / (slope[i - 1] + slope[i]);
  });
  return pts.map((p, i) => {
    if (!i) return `M${p[0]} ${p[1]}`;
    const a = pts[i - 1], dx = (p[0] - a[0]) / 3;
    return `C${a[0] + dx} ${a[1] + m[i - 1] * dx} ${p[0] - dx} ${p[1] - m[i] * dx} ${p[0]} ${p[1]}`;
  }).join(' ');
}

export function Delta({ delta, points }: { delta: number | null; points?: boolean }) {
  if (delta === null) return null;
  return <span className="delta">{delta >= 0 ? '↑' : '↓'} {Math.abs(delta * 100).toFixed(1)}{points ? ' pp' : '%'}</span>;
}

const tone = (delta: number | null, goodWhenUp: boolean) => (delta === null ? '' : delta >= 0 === goodWhenUp ? 'good' : 'bad');

/** The headline: total, change to the period before, and the line with its highest, lowest and last value. */
export function RevenueHero({ current, previous, days, lastDate, from }: {
  current: Order[]; previous: Order[] | null; days: number; lastDate: string; from: string;
}) {
  const [grain, setGrain] = useState<'Daily' | 'Weekly' | ''>('');
  const [hover, setHover] = useState<number | null>(null);
  const sales = compare(current, previous, 'sales');
  const short30 = days > 0 && days < 30;
  const size = short30 || (grain ? grain === 'Daily' : days === 30) ? 1 : 7;
  const points = buckets(current, from, lastDate, size).map((b) => ({
    end: b.end, label: size === 1 ? day(b.end) : `${day(b.start)} – ${day(b.end)}`, value: b.rows.reduce((n, o) => n + (o.gross ?? 0), 0),
  }));

  const W = 760, H = 300, L = 52, R = 14, T = 56, B = 26;
  const top = Math.max(...points.map((p) => p.value), 1) * 1.08;
  const x = (i: number) => L + (i * (W - L - R)) / Math.max(1, points.length - 1);
  const y = (v: number) => H - B - (v / top) * (H - B - T);
  const line = points.length ? smooth(points.map((p, i) => [x(i), y(p.value)])) : '';
  const values = points.map((p) => p.value);
  const hi = values.indexOf(Math.max(...values));
  const lo = values.indexOf(Math.min(...values));
  const end = points.length - 1;
  const anchor = (i: number) => (x(i) < L + 60 ? 'start' : x(i) > W - 90 ? 'end' : 'middle');
  const every = Math.max(1, Math.ceil(points.length / 7));

  return (
    <section className="card hero">
      <div className="panel-head">
        <h2>Total revenue <span className="muted">gross sales</span></h2>
        <select aria-label="Chart detail" value={size === 1 ? 'Daily' : 'Weekly'} disabled={short30}
          onChange={(e) => { setGrain(e.target.value as 'Daily' | 'Weekly'); setHover(null); }}>
          <option>Daily</option>
          <option>Weekly</option>
        </select>
      </div>
      <div className="hero-value">
        <strong>{euro(sales.value ?? 0)}</strong>
        <span className={`pill-delta ${tone(sales.delta, true)}`}><Delta delta={sales.delta} /></span>
      </div>
      <p className="muted">
        {days ? `vs ${day(addDays(lastDate, 1 - 2 * days))} – ${day(addDays(lastDate, -days))} (${euro(sales.before ?? 0)})` : 'Pick a period to compare with the one before.'}
      </p>
      {points.length > 1 && (
        <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label={`Gross sales, ${size === 1 ? 'daily' : 'weekly'}`} onMouseLeave={() => setHover(null)}
          onMouseMove={(e) => {
            const box = e.currentTarget.getBoundingClientRect();
            const px = ((e.clientX - box.left) / box.width) * W;
            setHover(Math.min(end, Math.max(0, Math.round(((px - L) / (W - L - R)) * end))));
          }}>
          <defs>
            <linearGradient id="glow" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--green)" stopOpacity="0.5" />
              <stop offset="100%" stopColor="var(--green)" stopOpacity="0" />
            </linearGradient>
          </defs>
          {[0, 0.25, 0.5, 0.75, 1].map((f) => (
            <g key={f}>
              <line x1={L} x2={W - R} y1={y(top * f)} y2={y(top * f)} className="grid-line" strokeDasharray={f ? '3 4' : undefined} />
              <text x={L - 8} y={y(top * f) + 4} textAnchor="end" className="axis">{short(top * f)}</text>
            </g>
          ))}
          <path d={`${line} L${x(end)} ${H - B} L${x(0)} ${H - B} Z`} fill="url(#glow)" />
          <path key={line} d={line} className="hero-line draw" pathLength="1" />
          {points.map((p, i) => i % every === 0 && <text key={p.end} x={x(i)} y={H - 8} textAnchor={anchor(i)} className="axis">{day(p.end)}</text>)}
          {hi !== end && (
            <g className="mark">
              <circle cx={x(hi)} cy={y(values[hi])} r="4" />
              <text x={x(hi)} y={y(values[hi]) - 10} textAnchor={anchor(hi)}>Highest {euro(values[hi])}</text>
            </g>
          )}
          {lo !== end && (
            <g className="mark low">
              <circle cx={x(lo)} cy={y(values[lo])} r="4" />
              <text x={x(lo)} y={Math.min(y(values[lo]) + 18, H - B - 4)} textAnchor={anchor(lo)}>Lowest {euro(values[lo])}</text>
            </g>
          )}
          <circle cx={x(end)} cy={y(values[end])} r="11" className="halo" />
          <circle cx={x(end)} cy={y(values[end])} r="5" className="end-dot" />
          <g className="last-box">
            <rect x={W - R - 150} y="2" width="150" height="42" rx="8" />
            <text x={W - R - 140} y="18" className="axis">Last · {points[end].label}{end === hi ? ' · highest' : end === lo ? ' · lowest' : ''}</text>
            <text x={W - R - 140} y="36" className="last-value">{euro(values[end])}</text>
          </g>
          {hover !== null && points[hover] && (
            <g className="mark">
              <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} className="grid-line" />
              <circle cx={x(hover)} cy={y(values[hover])} r="5" />
              <text x={L + 4} y="30" className="tip">{points[hover].label}: {euro(values[hover])}</text>
            </g>
          )}
        </svg>
      )}
    </section>
  );
}

export const ICONS: Record<string, string> = {
  cart: 'M3 4h2l2.4 11h10l2.6-8H6.2 M9 20h.1 M17 20h.1',
  tag: 'M12 3v18 M16 7.5c0-1.7-1.8-2.5-4-2.5s-4 1-4 3 2 2.8 4 3.5 4 1.5 4 3.7-1.800 3.300-4 3.300-4-1-4-2.800',
  clock: 'M12 3a9 9 0 1 0 .1 0z M12 7v5l3.5 2',
  box: 'M12 3l8 4.500v9L12 21l-8-4.500v-9z M4 7.500l8 4.500 8-4.500 M12 12v9',
  back: 'M9 7H5V3 M5 7a8.500 8.500 0 1 1-1 7',
  star: 'M12 3l2.7 5.6 6.1.8-4.5 4.3 1.1 6.1L12 17l-5.4 2.800 1.1-6.100-4.500-4.300 6.100-.800z',
  truck: 'M3 6h11v10H3z M14 10h4l3 3v3h-7 M7 18.500h.1 M17 18.500h.1',
};

/** A headline number with an icon, for pages without a period comparison. */
export function Tile({ label, value, note, icon }: { label: string; value: string; note?: string; icon: keyof typeof ICONS }) {
  return (
    <div className="card tile">
      <span className="trend-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="20" height="20"><path d={ICONS[icon]} /></svg>
      </span>
      <div className="trend-text">
        <span className="stat-label">{label}</span>
        <span className="stat-value">{value}</span>
        {note && <span className="muted">{note}</span>}
      </div>
    </div>
  );
}

/** A KPI with its change to the period before and its trend inside the period. */
export function TrendCard({ label, icon, measure, current, previous, days, lastDate, from, format, goodWhenUp = true }: {
  label: string; icon: keyof typeof ICONS; measure: Measure; current: Order[]; previous: Order[] | null;
  days: number; lastDate: string; from: string; format: (v: number) => string; goodWhenUp?: boolean;
}) {
  const c = compare(current, previous, measure);
  const spark = buckets(current, from, lastDate, days && days <= 30 ? 1 : 7)
    .map((b) => (b.rows.length ? compare(b.rows, null, measure).value : null))
    .filter((v): v is number => v !== null);
  const min = Math.min(...spark), max = Math.max(...spark);
  const pts: [number, number][] = spark.map((v, i) => [(i * 200) / Math.max(1, spark.length - 1), max === min ? 18 : 33 - ((v - min) / (max - min)) * 30]);
  return (
    <div className="card trend">
      <span className="trend-icon" aria-hidden="true">
        <svg viewBox="0 0 24 24" width="20" height="20"><path d={ICONS[icon]} /></svg>
      </span>
      <div className="trend-text">
        <span className="stat-label">{words(label)}</span>
        <span className="stat-value">{c.value === null ? 'n/a' : format(c.value)}</span>
      </div>
      <div className={`trend-delta ${tone(c.delta, goodWhenUp)}`}>
        <Delta delta={c.delta} points={c.points} />
        {c.before !== null && <span className="muted">was {format(c.before)}</span>}
      </div>
      {pts.length > 1 && (
        <svg viewBox="0 0 200 36" preserveAspectRatio="none" className="spark" aria-hidden="true"><path d={smooth(pts)} /></svg>
      )}
    </div>
  );
}

const SLICES = ['#7c3aed', '#c2740a', '#0f8f82'];

/** Revenue share of each warehouse; a warehouse keeps its colour whatever the filters are. */
export function RevenueDonut({ current, warehouses, picked, onPick }: {
  current: Order[]; warehouses: { code: string; name: string }[]; picked: string; onPick: (code: string) => void;
}) {
  const parts = warehouses.map((w, i) => ({
    key: w.code, label: w.name, colour: SLICES[i % SLICES.length],
    value: current.filter((o) => o.warehouse === w.code).reduce((n, o) => n + (o.gross ?? 0), 0),
  }));
  const total = parts.reduce((n, p) => n + p.value, 0);
  if (!total) return <p className="muted">No orders for these filters.</p>;
  let done = 0;
  return (
    <div className="donut">
      <svg viewBox="0 0 120 120" role="img" aria-label="Revenue by warehouse">
        {parts.filter((p) => p.value > 0).map((p) => {
          const share = (p.value / total) * 100;
          const start = done;
          done += share;
          return (
            <circle key={p.key} cx="60" cy="60" r="46" fill="none" stroke={p.colour} strokeWidth="16" pathLength="100"
              strokeDasharray={`${Math.max(0, share - 0.8)} ${100 - share + 0.8}`} strokeDashoffset={-start} transform="rotate(-90 60 60)">
              <title>{`${p.label}: ${euro(p.value)}`}</title>
            </circle>
          );
        })}
        <text x="60" y="60" textAnchor="middle" className="donut-total">{short(total)}</text>
        <text x="60" y="74" textAnchor="middle" className="axis">Total</text>
      </svg>
      <ul>
        {parts.map((p) => (
          <li key={p.key}>
            <button aria-pressed={picked === p.key} onClick={() => onPick(picked === p.key ? '' : p.key)}>
              <i style={{ background: p.colour }} />
              <span>{p.label}<span className="muted">{euro(p.value)} ({num((p.value / total) * 100, 1)}%)</span></span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

export { periodStart };
