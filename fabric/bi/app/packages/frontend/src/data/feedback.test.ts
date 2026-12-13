import { describe, expect, it } from 'vitest';
import fixtures from './fixtures.json';
import { daysLate, productName } from './metrics';
import { series } from './shape';
import type { AppData, Order } from './types';

const data = fixtures as unknown as AppData;

describe('page feedback', () => {
  it('counts days past the promise, to delivery or to the last data day', () => {
    const order = { status: 'delivered', onTime: 0, promisedDateKey: 20251201, deliveredTs: '2025-12-04T10:00:00' } as Order;
    expect(daysLate(order, '2025-12-15')).toBe(3);
    expect(daysLate({ ...order, status: 'shipped', deliveredTs: null }, '2025-12-15')).toBe(14);
    expect(daysLate({ ...order, onTime: 1 }, '2025-12-15')).toBeNull();
  });

  it('sums all categories of a warehouse per day', () => {
    const code = data.warehouses[0].code;
    const all = series(data.forecast, code, '');
    const total = data.forecast.filter((r) => r.warehouse === code).reduce((n, r) => n + r.finalQty, 0);
    expect(new Set(all.map((r) => r.dateKey)).size).toBe(all.length);
    expect(all.reduce((n, r) => n + r.finalQty, 0)).toBeCloseTo(total);
  });

  it('names a product by its category', () => {
    expect(productName('fashio_female_clothing')).toBe('Fashion female clothing');
    expect(productName(null)).toBe('Not in the data');
  });
});
