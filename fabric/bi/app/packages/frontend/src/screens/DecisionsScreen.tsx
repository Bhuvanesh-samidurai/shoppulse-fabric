import { Kpi, Panel } from '../components/charts';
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
      <div className="kpis">
        <Kpi label="Delay flags this session" value={num(Object.keys(flags).length)} />
        <Kpi label="Forecast overrides" value={num(Object.keys(overrides).length)} />
        <Kpi label="Reorder policies" value={num(Object.keys(policies).length)} />
        <Kpi label="Stored in Gold at export" value={num(stored.length)} />
      </div>
      <Panel title="Actions this session" action={<button disabled={!mine.length} onClick={() => download('decisions.csv', mine)}>Export CSV</button>}>
        {mine.length ? (
          <table>
            <thead><tr><th>Type</th><th>Item</th><th>Value</th><th>Note</th><th>State</th></tr></thead>
            <tbody>{mine.map((m) => <tr key={m.kind + m.target}><td>{m.kind}</td><td>{m.target}</td><td>{m.value}</td><td>{m.note}</td><td>{m.state}</td></tr>)}</tbody>
          </table>
        ) : <p className="muted">Nothing yet. Flag a delay on Delivery Tracking, or set a forecast or reorder rule on Products & Inventory.</p>}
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
