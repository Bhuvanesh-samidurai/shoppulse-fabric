import { describe, expect, it } from 'vitest';
import fixtures from './fixtures.json';
import { NO_FILTERS, select } from './metrics';
import { buckets, compare, periodStart, shipmentsOf, warehouseBoard } from './trend';
import type { AppData } from './types';

const data = fixtures as unknown as AppData;
const last = data.meta[0].lastOrderDate.slice(0, 10);

describe('trend', () => {
  it('buckets full windows counted back from the last day', () => {
    const { current } = select(data.orders, { ...NO_FILTERS, days: 90 }, last);
    const weeks = buckets(current, periodStart(data.orders, 90, last), last, 7);
    expect(weeks).toHaveLength(12);
    expect(weeks[11].end).toBe(last);
    const inside = current.filter((o) => o.date >= weeks[0].start);
    expect(weeks.reduce((n, w) => n + w.rows.length, 0)).toBe(inside.length);
  });
  it('counts trucks and warehouse boards from the orders in view', () => {
    expect(shipmentsOf(data.orders).reduce((n, s) => n + s.parcels, 0))
      .toBe(data.orders.filter((o) => o.shippedTs && o.carrier !== 'unknown').length);
    expect(shipmentsOf([])).toEqual([]);
    const boards = data.warehouses.map((w) => warehouseBoard(w, data.orders));
    expect(boards.reduce((n, b) => n + b.orders, 0)).toBe(data.orders.length);
    expect(warehouseBoard(data.warehouses[0], []).on_time_pct).toBeNull();
  });
  it('compares counts in percent and rates in points', () => {
    const o = data.orders[0];
    const onTime = { ...o, onTime: 1 };
    const late = { ...o, onTime: 0 };
    expect(compare([onTime, onTime, onTime], [onTime, late], 'orders').delta).toBeCloseTo(0.5);
    expect(compare([onTime], [onTime, late], 'onTime').delta).toBeCloseTo(0.5);
    expect(compare([onTime], null, 'orders').delta).toBeNull();
  });
});
