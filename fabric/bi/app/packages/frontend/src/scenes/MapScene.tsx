import { useEffect, useMemo, useState } from 'react';
import { Agent, num, reducedMotion } from '../components/ui';
import { busiestWeek, project, truckAt, truckRuns, weeks } from '../data/shape';
import { shipmentsOf } from '../data/trend';
import type { AppData, Order } from '../data/types';

/** Simplified outline of Germany (lon, lat), for orientation only. */
const OUTLINE: [number, number][] = [
  [8.6, 54.9], [9.9, 54.8], [10.9, 54.4], [11.1, 54.0], [12.5, 54.5], [13.7, 54.5], [14.2, 53.9], [14.4, 53.3],
  [14.1, 52.8], [14.7, 52.1], [15.0, 51.3], [14.3, 51.0], [13.0, 50.5], [12.2, 50.3], [12.5, 49.7], [13.8, 48.8],
  [13.0, 48.3], [13.0, 47.5], [11.1, 47.4], [10.2, 47.3], [9.6, 47.5], [7.6, 47.6], [7.6, 48.1], [8.2, 49.0],
  [6.4, 49.2], [6.1, 50.1], [6.0, 50.8], [6.2, 51.5], [6.7, 51.9], [7.0, 52.2], [6.7, 52.6], [7.2, 53.3],
  [8.0, 53.7], [8.9, 53.9],
];
export const CARRIER_COLOURS: Record<string, string> = {
  'DHL Paket': '#CC79A7', 'DPD Deutschland': '#D55E00', 'Hermes Germany': '#009E73',
};
const SPEED = 45; // map units per second

function useClock(running: boolean) {
  const [t, setT] = useState(0);
  useEffect(() => {
    if (!running) return;
    let frame = 0;
    let last = performance.now();
    const tick = (now: number) => {
      setT((v) => v + (now - last) / 1000);
      last = now;
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [running]);
  return t;
}

export function MapScene({ data, orders, onOpen }: { data: AppData; orders: Order[]; onOpen: (code: string) => void }) {
  const shipments = useMemo(() => shipmentsOf(orders), [orders]);
  const allWeeks = useMemo(() => weeks(shipments), [shipments]);
  const [chosen, setWeek] = useState('');
  const week = allWeeks.includes(chosen) ? chosen : shipments.length ? busiestWeek(shipments) : '';
  const [playing, setPlaying] = useState(() => !reducedMotion());
  const [picked, setPicked] = useState<string | null>(null);
  const [zoom, setZoom] = useState<string | null>(null);
  const clock = useClock(playing && !zoom);
  const runs = useMemo(() => truckRuns(shipments, week, data.warehouses, data.regions), [shipments, data, week]);
  const trucks = runs.map((run, i) => ({ run, state: truckAt(run, clock * SPEED + i * 70) }));
  const outline = OUTLINE.map(([lon, lat]) => { const p = project(lat, lon); return `${p.x},${p.y}`; }).join(' ');
  const target = data.warehouses.find((w) => w.code === zoom);
  const focus = target ? project(target.lat, target.lon) : null;

  const open = (code: string) => {
    if (reducedMotion()) return onOpen(code);
    setZoom(code);
    window.setTimeout(() => onOpen(code), 750);
  };
  const press = (e: React.KeyboardEvent, action: () => void) => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); action(); }
  };

  return (
    <div className="live">
      <section className="card map-card">
        <div className="toolbar">
          <label>Week of handover
            <select value={week} onChange={(e) => setWeek(e.target.value)}>
              {allWeeks.map((w) => <option key={w}>{w}</option>)}
            </select>
          </label>
          <button onClick={() => setPlaying(!playing)}>{playing ? 'Pause trucks' : 'Drive trucks'}</button>
          <span className="muted">Click a warehouse to go inside.</span>
        </div>
        <svg viewBox="-10 -5 560 725" className="map" role="group"
          aria-label={`Map of Germany with ${data.warehouses.length} warehouses and ${runs.length} trucks`}>
          <g style={{ transform: focus ? `translate(${270 - focus.x * 5}px, ${355 - focus.y * 5}px) scale(5)` : 'none' }} className="zoomer">
            <polygon points={outline} className="country" stroke="var(--peri)" strokeWidth="2" strokeLinejoin="round" />
            {data.mapDots.map((d, i) => { const p = project(d.lat, d.lon); return <circle key={i} cx={p.x} cy={p.y} r="2" fill="var(--peri)" opacity=".35" />; })}
            {trucks.map(({ run }) => (
              <polyline key={run.id} points={[run.home, ...run.stops, run.home].map((p) => `${p.x},${p.y}`).join(' ')}
                fill="none" stroke={CARRIER_COLOURS[run.carrier] ?? '#555'} strokeWidth={picked === run.id ? 2.5 : 1}
                strokeDasharray="4 5" opacity={picked && picked !== run.id ? 0.1 : picked ? 0.9 : 0.35} />
            ))}
            {trucks.map(({ run, state }) => (
              <g key={run.id} transform={`translate(${state.x} ${state.y})`} className="truck" role="button" tabIndex={0}
                aria-label={`${run.carrier} truck from ${run.warehouse}, ${state.onBoard} parcels on board, heading to ${state.heading}`}
                onClick={() => setPicked(picked === run.id ? null : run.id)}
                onKeyDown={(e) => press(e, () => setPicked(picked === run.id ? null : run.id))}>
                <rect x="-13" y="-9" width="17" height="13" rx="2" fill={CARRIER_COLOURS[run.carrier] ?? '#555'} />
                <path d="M4 -5 h6 l4 5 v4 h-10 z" fill="var(--indigo)" />
                <circle cx="-7" cy="6" r="3" fill="#222" /><circle cx="8" cy="6" r="3" fill="#222" />
                <g transform="translate(-4 -17)">
                  <rect x="-11" y="-8" width="22" height="14" rx="7" className="pill" stroke="var(--peri)" />
                  <text y="3" textAnchor="middle" className="count">{state.onBoard}</text>
                </g>
                {state.dropped && (
                  <text y="22" textAnchor="middle" className="drop">{`−${state.dropped.parcels} ${state.dropped.region}`}</text>
                )}
              </g>
            ))}
            {data.warehouses.map((w) => {
              const p = project(w.lat, w.lon);
              return (
                <g key={w.code} transform={`translate(${p.x} ${p.y})`} className="warehouse-pin" role="button" tabIndex={0}
                  aria-label={`Open ${w.name}`} onClick={() => open(w.code)} onKeyDown={(e) => press(e, () => open(w.code))}>
                  <circle r="26" fill="var(--peri)" opacity=".25" className="pulse" />
                  <path d="M-18 14 V-6 L0 -18 L18 -6 V14 Z" fill="var(--indigo)" />
                  <rect x="-9" y="0" width="18" height="14" fill="var(--cream)" />
                  <path d="M-9 4 H9 M-9 8 H9" stroke="var(--indigo)" strokeWidth="1" />
                  <text y="-24" textAnchor="middle" className="pin-label">{w.name}</text>
                </g>
              );
            })}
          </g>
        </svg>
        <p className="muted note">
          A truck is a visual grouping: all parcels one warehouse handed to one carrier in that week. Route order is illustrative.
          Parcels without a carrier in the data are not drawn. Warehouse and carrier events are simulated.
        </p>
      </section>

      <div className="side">
        <Agent name="Dispatch helper">
          {week
            ? `${num(runs.reduce((n, r) => n + r.parcels, 0))} parcels on ${runs.length} trucks in the week of ${week}. Tap a truck to follow its route.`
            : 'No parcels with a carrier for these filters.'}
        </Agent>
        <section className="card">
          <h2>Trucks</h2>
          <table>
            <thead><tr><th>Carrier</th><th>From</th><th className="n">On board</th><th>Heading to</th></tr></thead>
            <tbody>
              {trucks.map(({ run, state }) => (
                <tr key={run.id} className={picked === run.id ? 'selected' : ''} onClick={() => setPicked(picked === run.id ? null : run.id)}>
                  <td><span className="swatch" style={{ background: CARRIER_COLOURS[run.carrier] ?? '#555' }} />{run.carrier}</td>
                  <td>{run.warehouse}</td>
                  <td className="n">{state.onBoard} / {run.parcels}</td>
                  <td>{state.heading === 'warehouse' ? 'back to warehouse' : state.heading}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {picked && runs.filter((r) => r.id === picked).map((r) => (
            <p key={r.id}><strong>Route:</strong> {r.stops.map((s) => `${s.region} (${s.parcels})`).join(' → ')}</p>
          ))}
        </section>
      </div>
    </div>
  );
}
