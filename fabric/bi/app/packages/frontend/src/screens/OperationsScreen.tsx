import { BarList, Kpi, Panel } from '../components/charts';
import { num, pct } from '../components/ui';
import { groupSum, kpis } from '../data/metrics';
import type { AppData, Order } from '../data/types';
import { WarehouseScene } from '../scenes/WarehouseScene';

export function OperationsScreen({ data, orders, warehouse, onWarehouse }: {
  data: AppData; orders: Order[]; warehouse: string; onWarehouse: (code: string) => void;
}) {
  const now = kpis(orders);
  const known = orders.filter((o) => o.carrier !== 'unknown' && o.onTime !== null);
  const carriers = [...new Set(known.map((o) => o.carrier))].sort()
    .map((label) => ({ label, value: kpis(known.filter((o) => o.carrier === label)).onTime ?? 0 }));
  return (
    <div className="screen">
      <div className="kpis">
        <Kpi label="On-time delivery" value={pct(now.onTime)} />
        <Kpi label="Shipped in full" value={pct(now.inFull)} />
        <Kpi label="Pick to ship" value={now.pickToShip === null ? 'n/a' : `${num(now.pickToShip, 1)} h`} />
        <Kpi label="Return rate" value={pct(now.returnRate)} />
        <Kpi label="Refunds" value={`€${num(now.refunds)}`} />
        <Kpi label="Freight charged" value={`€${num(now.freight)}`} />
      </div>
      <div className="toolbar">
        {data.warehouses.map((w) => (
          <button key={w.code} aria-pressed={warehouse === w.code} onClick={() => onWarehouse(w.code)}>{w.name}</button>
        ))}
      </div>
      <WarehouseScene key={warehouse} data={data} code={warehouse} />
      <div className="row">
        <Panel title="Orders by status">
          <BarList rows={groupSum(orders, (o) => o.status, () => 1)} format={(v) => num(v)} />
        </Panel>
        <Panel title="On time by carrier" note={`Only ${num(known.length)} delivered orders name a carrier: a rough look.`}>
          <BarList rows={carriers} format={(v) => pct(v)} />
        </Panel>
      </div>
    </div>
  );
}
