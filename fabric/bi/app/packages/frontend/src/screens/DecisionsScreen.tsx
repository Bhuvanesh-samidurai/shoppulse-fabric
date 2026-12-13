import { Panel } from '../components/charts';
import { Tile } from '../components/hero';
import { flagLabel, type Flag } from '../components/FlagDialog';
import { num } from '../components/ui';
import { toCsv } from '../data/metrics';
import type { AppData } from '../data/types';
import type { Override, Policy } from './PlanScreen';

export function download(name: string, rows: object[]) {
  const url = URL.createObjectURL(new Blob([toCsv(rows)], { type: 'text/csv' }));
  const link = Object.assign(document.createElement('a'), { href: url, download: name });
  link.click();
  URL.revokeObjectURL(url);
}

export function DecisionsScreen({ data, flags, overrides, policies }: {
  data: AppData; flags: Record<string, Flag>; overrides: Record<string, Override>; policies: Record<string, Policy>;
}) {
  const state = (saved: boolean) => (saved ? 'saved to Dev' : 'demo, not saved');
  const mine = [
    ...Object.entries(flags).map(([id, f]) => ({ kind: 'Delay flag', target: id.slice(0, 8), value: flagLabel(f.type), note: f.comment, state: state(f.saved) })),
    ...Object.entries(overrides).map(([key, o]) => ({ kind: 'Forecast override', target: key.replaceAll('|', ' · '), value: `${o.qty} units`, note: '', state: state(o.saved) })),
    ...Object.entries(policies).map(([key, p]) => ({ kind: 'Reorder policy', target: key.replaceAll('|', ' · '), value: `${p.safetyStock} / ${p.reorderPoint} / ${p.maxStock}`, note: '', state: state(p.saved) })),
  ];
  const stored = data.savedDecisions;
  return (
    <div className="screen">
      <div className="tiles">
        <Tile icon="clock" label="Delay flags" value={num(Object.keys(flags).length)} note="this session" />
        <Tile icon="box" label="Forecast overrides" value={num(Object.keys(overrides).length)} note="this session" />
        <Tile icon="tag" label="Reorder policies" value={num(Object.keys(policies).length)} note="this session" />
        <Tile icon="star" label="Stored decisions" value={num(stored.length)} note="in Gold at export" />
      </div>
      <Panel title="Action log" action={<button disabled={!mine.length} onClick={() => download('decisions.csv', mine)}>Export CSV</button>}>
        {mine.length ? (
          <ol className="timeline">
            {mine.map((m) => (
              <li key={m.kind + m.target}>
                <strong>{m.kind}</strong> <code>{m.target}</code> <span className="chip">{m.value}</span>
                <span className="muted">{m.note ? `${m.note} · ` : ''}{m.state}</span>
              </li>
            ))}
          </ol>
        ) : <p className="muted">Nothing yet. Flag an order below or on Delivery Tracking, or set a rule on Products & Inventory.</p>}
      </Panel>
      {stored.length > 0 && (
        <Panel title="Stored decisions (Gold, at export)">
          <table>
            <thead><tr><th>Type</th><th>Item</th><th>Value</th><th>Note</th><th>Changed</th></tr></thead>
            <tbody>{stored.map((d) => <tr key={d.kind + d.target}><td>{d.kind}</td><td>{d.target}</td><td>{d.value}</td><td>{d.note}</td><td>{d.changedAt.slice(0, 16)}</td></tr>)}</tbody>
          </table>
        </Panel>
      )}
    </div>
  );
}
