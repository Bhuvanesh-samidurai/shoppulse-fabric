import { BarList, Panel } from '../components/charts';
import { euro, periodStart, RevenueDonut, RevenueHero, TrendCard } from '../components/hero';
import { num, pct } from '../components/ui';
import { groupSum, kpis, select, type Filters } from '../data/metrics';
import type { Order } from '../data/types';

export function OverviewScreen({ all, warehouses, current, previous, lastDate, filters, setFilters }: {
  all: Order[]; warehouses: { code: string; name: string }[]; current: Order[]; previous: Order[] | null; lastDate: string; filters: Filters; setFilters: (f: Filters) => void;
}) {
  const without = (key: 'warehouse' | 'region' | 'category') => select(all, { ...filters, [key]: '' }, lastDate).current;
  const reviews = current.filter((o) => o.score !== null);
  const period = { current, previous, days: filters.days, lastDate, from: periodStart(all, filters.days, lastDate) };
  return (
    <div className="screen">
      <div className="hero-grid compact">
        <RevenueHero {...period} />
        <div className="side">
          <TrendCard {...period} label="Orders" icon="cart" measure="orders" format={(v) => num(v)} />
          <TrendCard {...period} label="Average order value" icon="tag" measure="orderValue" format={(v) => `€${num(v, 2)}`} />
          <TrendCard {...period} label="On-time delivery" icon="clock" measure="onTime" format={(v) => pct(v)} />
        </div>
      </div>
      <div className="hero-grid compact">
        <div className="pair">
        <Panel title="Revenue breakdown" note="By warehouse. Click one to filter every page.">
          <RevenueDonut current={without('warehouse')} warehouses={warehouses} picked={filters.warehouse} onPick={(warehouse) => setFilters({ ...filters, warehouse })} />
          <table className="compare">
            <thead><tr><th>Warehouse</th><th className="n">Orders</th><th className="n">Avg order</th><th className="n">On time</th></tr></thead>
            <tbody>
              {warehouses.map((w) => {
                const k = kpis(without('warehouse').filter((o) => o.warehouse === w.code));
                return (
                  <tr key={w.code} className={filters.warehouse === w.code ? 'selected' : ''}>
                    <td>{w.name.replace('Fulfilment ', '')}</td><td className="n">{num(k.orders)}</td>
                    <td className="n">{k.orderValue === null ? 'n/a' : `€${num(k.orderValue, 2)}`}</td><td className="n">{pct(k.onTime)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Panel>
        <Panel title="Top states" note="Click a bar to filter every page.">
          <BarList rows={groupSum(without('region'), (o) => o.region, (o) => o.gross ?? 0)} format={euro}
            picked={filters.region} onPick={(region) => setFilters({ ...filters, region })} limit={16} />
        </Panel>
        </div>
        <div className="side stack">
          <TrendCard {...period} label="Return rate" icon="back" measure="returnRate" format={(v) => pct(v)} goodWhenUp={false} />
          <TrendCard {...period} label="Review score" icon="star" measure="reviewScore" format={(v) => num(v, 2)} />
          <Panel title="Customer voice" note={`${num(reviews.length)} reviewed orders.`}>
            <BarList rows={groupSum(reviews, (o) => `${o.score} stars`, () => 1).sort((a, b) => b.label.localeCompare(a.label))} format={(v) => num(v)} />
          </Panel>
        </div>
      </div>
      <div className="pair">
        <Panel title="Top categories" note="Click a bar to filter every page.">
          <BarList rows={groupSum(without('category'), (o) => o.category, (o) => o.gross ?? 0)} format={euro}
            picked={filters.category} onPick={(category) => setFilters({ ...filters, category })} limit={6} />
        </Panel>
        <Panel title="What reviews are about" note="Topic tagged by the pipeline, only where there is review text.">
          <BarList rows={groupSum(reviews, (o) => o.topic, () => 1)} format={(v) => num(v)} limit={6} />
        </Panel>
      </div>
    </div>
  );
}
