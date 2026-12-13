import { describe, expect, it } from 'vitest';
import fixtures from './fixtures.json';
import { change, groupSum, isDelayed, kpis, NO_FILTERS, select, toCsv, weekly } from './metrics';
import type { AppData, Order } from './types';

const data = fixtures as unknown as AppData;
const last = data.meta[0].lastOrderDate.slice(0, 10);
const gross = (o: Order) => o.gross ?? 0;

describe('metrics', () => {
  it('has one row per order', () => {
    expect(data.orders).toHaveLength(data.meta[0].orders);
    expect(new Set(data.orders.map((o) => o.id)).size).toBe(data.orders.length);
  });
  it('splits a period and the one before it without overlap', () => {
    const { current, previous } = select(data.orders, { ...NO_FILTERS, days: 30 }, last);
    expect(current.length).toBeGreaterThan(0);
    expect(previous!.some((o) => current.includes(o))).toBe(false);
  });
  it('groups and weeks add up to the total', () => {
    const total = kpis(data.orders).sales;
    expect(weekly(data.orders, gross).reduce((n, w) => n + w.value, 0)).toBeCloseTo(total);
    expect(groupSum(data.orders, (o) => o.warehouse, gross).reduce((n, g) => n + g.value, 0)).toBeCloseTo(total);
  });
  it('has no change without a previous value', () => {
    expect(change(5, 0)).toBeNull();
    expect(change(6, 5)).toBeCloseTo(0.2);
  });
  it('knows a delay and escapes formulas in CSV', () => {
    const o = data.orders[0];
    expect(isDelayed({ ...o, status: 'delivered', onTime: 0 }, last)).toBe(true);
    expect(isDelayed({ ...o, status: 'shipped', promisedDateKey: 20200101 }, last)).toBe(true);
    expect(isDelayed({ ...o, status: 'canceled', promisedDateKey: 20200101 }, last)).toBe(false);
    expect(toCsv([{ a: '=1+1' }])).toBe('a\n"\'=1+1"');
  });
});
