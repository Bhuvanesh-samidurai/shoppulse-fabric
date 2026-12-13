/** Time buckets and previous-period comparison for the cards and the sales chart: pure, covered by trend.test.ts. */
import { addDays, kpis } from './metrics';
import { mondayOf } from './shape';
import type { Order, Shipment, Warehouse } from './types';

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

/** Parcels per warehouse, carrier, handover week and state, for the trucks. Orders without a carrier are not drawn. */
export function shipmentsOf(orders: Order[]): Shipment[] {
  const out = new Map<string, Shipment>();
  for (const o of orders) {
    if (!o.shippedTs || o.carrier === 'unknown') continue;
    const week = mondayOf(o.shippedTs.slice(0, 10));
    const key = `${o.warehouse}|${o.carrier}|${week}|${o.region}`;
    const found = out.get(key);
    if (found) found.parcels += 1;
    else out.set(key, { warehouse: o.warehouse, carrier: o.carrier, week, region: o.region, parcels: 1 });
  }
  return [...out.values()];
}

/** The warehouse board, counted from the orders in view. Stock is the latest snapshot and is left as it is. */
export function warehouseBoard(warehouse: Warehouse, orders: Order[]): Warehouse {
  const rows = orders.filter((o) => o.warehouse === warehouse.code);
  const k = kpis(rows);
  const otif = rows.filter((o) => o.onTime !== null && o.inFull !== null);
  const status = (...s: string[]) => rows.filter((o) => s.includes(o.status)).length;
  return {
    ...warehouse,
    orders: rows.length,
    delivered: status('delivered'),
    in_warehouse: status('open', 'picked', 'packed'),
    on_the_road: status('shipped'),
    on_time_pct: k.onTime,
    otif_pct: otif.length ? otif.filter((o) => o.onTime === 1 && o.inFull === 1).length / otif.length : null,
    pick_to_ship_hours: k.pickToShip,
  };
}
