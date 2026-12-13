import { AreaChart, BarList, Kpi, Panel } from '../components/charts';
import { num, pct } from '../components/ui';
import { change, groupSum, kpis, weekly, type Filters } from '../data/metrics';
import type { Order } from '../data/types';

export const euro = (v: number) => `€${num(v)}`;

export function OverviewScreen({ current, previous, filters, setFilters }: {
  current: Order[]; previous: Order[] | null; filters: Filters; setFilters: (f: Filters) => void;
}) {
  const now = kpis(current);
  const before = previous ? kpis(previous) : null;
  const vs = (key: keyof ReturnType<typeof kpis>) => change(now[key], before?.[key]);
  /** Rates change in percentage points, not percent of a percent. */
  const pp = (a: number | null, b: number | null | undefined) => (a === null || b === null || b === undefined ? null : a - b);
  const reviews = current.filter((o) => o.score !== null);
  return (
    <div className="screen">
      <div className="kpis">
        <Kpi label="Gross sales" value={euro(now.sales)} delta={vs('sales')} />
        <Kpi label="Orders" value={num(now.orders)} delta={vs('orders')} />
        <Kpi label="Average order value" value={now.orderValue === null ? 'n/a' : `€${num(now.orderValue, 2)}`} delta={vs('orderValue')} />
        <Kpi label="On-time delivery" value={pct(now.onTime)} delta={pp(now.onTime, before?.onTime)} points />
        <Kpi label="Return rate" value={pct(now.returnRate)} delta={pp(now.returnRate, before?.returnRate)} goodWhenUp={false} points />
        <Kpi label="Review score" value={num(now.reviewScore, 2)} delta={vs('reviewScore')} />
      </div>
      <Panel title="Gross sales per week">
        <AreaChart points={weekly(current, (o) => o.gross ?? 0)} format={euro} label="Gross sales per week" />
      </Panel>
      <div className="row">
        <Panel title="Top categories" note="Click a bar to filter every page.">
          <BarList rows={groupSum(current, (o) => o.category, (o) => o.gross ?? 0)} format={euro}
            picked={filters.category} onPick={(category) => setFilters({ ...filters, category })} />
        </Panel>
        <Panel title="Top states" note="Click a bar to filter every page.">
          <BarList rows={groupSum(current, (o) => o.region, (o) => o.gross ?? 0)} format={euro}
            picked={filters.region} onPick={(region) => setFilters({ ...filters, region })} />
        </Panel>
      </div>
      <div className="row">
        <Panel title="Customer voice" note={`${num(reviews.length)} reviewed orders.`}>
          <BarList rows={groupSum(reviews, (o) => `${o.score} stars`, () => 1).sort((a, b) => b.label.localeCompare(a.label))} format={(v) => num(v)} />
        </Panel>
        <Panel title="What reviews are about" note="Topic tagged by the pipeline, only where there is review text.">
          <BarList rows={groupSum(reviews, (o) => o.topic, () => 1)} format={(v) => num(v)} limit={6} />
        </Panel>
      </div>
    </div>
  );
}
