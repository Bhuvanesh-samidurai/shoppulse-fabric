import { BarList, Panel } from '../components/charts';
import { TrendCard } from '../components/hero';
import { num, pct } from '../components/ui';
import { groupSum, kpis } from '../data/metrics';
import { warehouseBoard } from '../data/trend';
import type { AppData, Order } from '../data/types';
import { WarehouseScene } from '../scenes/WarehouseScene';

export function OperationsScreen({ data, orders, period, warehouse, onWarehouse }: {
  data: AppData; orders: Order[]; warehouse: string; onWarehouse: (code: string) => void;
  period: { current: Order[]; previous: Order[] | null; days: number; lastDate: string; from: string };
}) {
  const known = orders.filter((o) => o.carrier !== 'unknown' && o.onTime !== null);
  const carriers = [...new Set(known.map((o) => o.carrier))].sort()
    .map((label) => ({ label, value: kpis(known.filter((o) => o.carrier === label)).onTime ?? 0 }));
  const scene = data.warehouses.find((w) => w.code === warehouse) ?? data.warehouses[0];
  return (
    <div className="screen">
      <div className="kpis wide">
        <TrendCard {...period} label="On-time delivery" icon="clock" measure="onTime" format={(v) => pct(v)} />
        <TrendCard {...period} label="Shipped in full" icon="box" measure="inFull" format={(v) => pct(v)} />
        <TrendCard {...period} label="Pick to ship" icon="truck" measure="pickToShip" format={(v) => `${num(v, 1)} h`} goodWhenUp={false} />
        <TrendCard {...period} label="Return rate" icon="back" measure="returnRate" format={(v) => pct(v)} goodWhenUp={false} />
        <TrendCard {...period} label="Refunds" icon="tag" measure="refunds" format={(v) => `€${num(v)}`} goodWhenUp={false} />
        <TrendCard {...period} label="Freight charged" icon="cart" measure="freight" format={(v) => `€${num(v)}`} />
      </div>
      <div className="toolbar">
        {data.warehouses.map((w) => (
          <button key={w.code} aria-pressed={warehouse === w.code} onClick={() => onWarehouse(warehouse === w.code ? '' : w.code)}>{w.name}</button>
        ))}
      </div>
      <WarehouseScene key={scene.code} data={data} board={warehouseBoard(scene, orders)} />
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
