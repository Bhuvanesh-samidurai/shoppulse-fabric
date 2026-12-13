import { useState, type ReactNode } from 'react';
import { num } from './ui';

/** Category codes read as words; the value used for filtering stays unchanged. */
const SPELLING: Record<string, string> = { fashio: 'fashion', costruction: 'construction' }; // typos in the source category codes
export const words = (s: string) => s.replace(/fashio(?=_)|costruction/g, (t) => SPELLING[t]).replaceAll('_', ' ');

export function Kpi({ label, value, delta, goodWhenUp = true, points = false }: {
  label: string; value: string; delta?: number | null; goodWhenUp?: boolean; points?: boolean;
}) {
  const known = delta !== undefined && delta !== null;
  return (
    <div className="card kpi">
      <span className="stat-label">{label}</span>
      <span className="stat-value">{value}</span>
      {known && (
        <span className={delta >= 0 === goodWhenUp ? 'up' : 'down'}>{delta >= 0 ? '▲' : '▼'} {Math.abs(delta * 100).toFixed(1)}{points ? ' pp' : '%'} vs previous</span>
      )}
    </div>
  );
}

export function Panel({ title, note, children, action }: { title: string; note?: string; children: ReactNode; action?: ReactNode }) {
  return (
    <section className="card">
      <div className="panel-head"><h2>{title}</h2>{action}</div>
      {note && <p className="muted">{note}</p>}
      {children}
    </section>
  );
}

/** One series over time, with hover. */
export function AreaChart({ points, format, label }: { points: { label: string; value: number }[]; format: (v: number) => string; label: string }) {
  const [hover, setHover] = useState<number | null>(null);
  if (!points.length) return <p className="muted">No orders for these filters.</p>;
  const W = 1000, H = 230, L = 56, B = 24, T = 16;
  const max = Math.max(...points.map((p) => p.value), 1) * 1.15;
  const step = (W - L - 16) / Math.max(1, points.length - 1);
  const x = (i: number) => L + i * step;
  const y = (v: number) => H - B - (v / max) * (H - B - T);
  const line = points.map((p, i) => `${i ? 'L' : 'M'}${x(i)} ${y(p.value)}`).join(' ');
  const every = Math.ceil(points.length / 9);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label={label} onMouseLeave={() => setHover(null)}
      onMouseMove={(e) => {
        const box = e.currentTarget.getBoundingClientRect();
        setHover(Math.min(points.length - 1, Math.max(0, Math.round((((e.clientX - box.left) / box.width) * W - L) / step))));
      }}>
      {[0, 0.5, 1].map((f) => (
        <g key={f}>
          <line x1={L} x2={W - 16} y1={y(max * f)} y2={y(max * f)} className="grid-line" />
          <text x={L - 6} y={y(max * f) + 4} textAnchor="end" className="axis">{num(max * f)}</text>
        </g>
      ))}
      <path d={`${line} L${x(points.length - 1)} ${H - B} L${L} ${H - B} Z`} className="area" />
      <path key={line} d={line} fill="none" className="series draw" strokeWidth="2" pathLength="1" />
      {points.map((p, i) => i % every === 0 && <text key={p.label} x={x(i)} y={H - 6} textAnchor="middle" className="axis">{p.label.slice(5)}</text>)}
      {hover !== null && points[hover] && (
        <g>
          <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} className="grid-line" strokeDasharray="3 3" />
          <circle cx={x(hover)} cy={y(points[hover].value)} r="5" className="dot" />
          <text x={Math.min(x(hover) + 8, W - 230)} y={T + 6} className="tip">Week of {points[hover].label}: {format(points[hover].value)}</text>
        </g>
      )}
    </svg>
  );
}

/** Ranked bars. With `onPick`, a click filters the whole app by that row. */
export function BarList({ rows, format, onPick, picked, limit = 8 }: {
  rows: { label: string; value: number }[]; format: (v: number) => string; onPick?: (label: string) => void; picked?: string; limit?: number;
}) {
  const max = Math.max(...rows.map((r) => r.value), 1e-9);
  if (!rows.length) return <p className="muted">No orders for these filters.</p>;
  return (
    <ul className="barlist">
      {rows.slice(0, limit).map((r) => (
        <li key={r.label}>
          <button disabled={!onPick} aria-pressed={onPick ? picked === r.label : undefined} onClick={() => onPick?.(picked === r.label ? '' : r.label)}>
            <span className="bar-label">{words(r.label)}</span>
            <span className="bar-track"><i style={{ width: `${(r.value / max) * 100}%` }} /></span>
            <span className="bar-value">{format(r.value)}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}
