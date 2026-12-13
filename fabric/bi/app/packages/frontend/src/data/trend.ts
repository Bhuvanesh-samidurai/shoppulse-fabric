/** Time buckets and previous-period comparison for the cards and the sales chart: pure, covered by trend.test.ts. */
import { addDays, kpis } from './metrics';
import type { Order } from './types';

export type Measure = keyof ReturnType<typeof kpis>;
/** Rates are compared in percentage points, everything else in percent. */
const RATES: Measure[] = ['onTime', 'inFull', 'returnRate'];

export function periodStart(orders: Order[], days: number, lastDate: string): string {
  if (days) return addDays(lastDate, 1 - days);
  return orders.reduce((min, o) => (o.date < min ? o.date : min), lastDate);
}

/**
 * Windows of `size` days counted back from `to`, oldest first. Counting from the end keeps the last point a
 * full window; an incomplete window at the start is left out.
 */
export function buckets(rows: Order[], from: string, to: string, size: number) {
  const out: { start: string; end: string; rows: Order[] }[] = [];
  for (let end = to; addDays(end, 1 - size) >= from; end = addDays(end, -size)) {
    out.unshift({ start: addDays(end, 1 - size), end, rows: [] });
  }
  if (!out.length) return out;
  const first = out[0].start;
  for (const o of rows) {
    if (o.date < first || o.date > to) continue;
    const back = Math.round((Date.parse(to) - Date.parse(o.date)) / 86_400_000);
    out[out.length - 1 - Math.floor(back / size)].rows.push(o);
  }
  return out;
}

export function compare(current: Order[], previous: Order[] | null, key: Measure) {
  const value = kpis(current)[key];
  const before = previous ? kpis(previous)[key] : null;
  const points = RATES.includes(key);
  let delta: number | null = null;
  if (value !== null && before !== null) delta = points ? value - before : before ? value / before - 1 : null;
  return { value, before, delta, points };
}
