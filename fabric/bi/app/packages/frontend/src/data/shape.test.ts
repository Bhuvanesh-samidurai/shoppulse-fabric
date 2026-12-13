import { describe, expect, it } from 'vitest';
import fixtures from './fixtures.json';
import { busiestWeek, mondayOf, orderQty, truckAt, truckRuns, weeklyTotals, weeks, series, categories } from './shape';
import type { AppData } from './types';
import { demoWriteBack, validate } from './writeback';

const data = fixtures as unknown as AppData;

describe('truck runs', () => {
  it('carry every parcel of the week exactly once', () => {
    for (const week of weeks(data.shipments)) {
      const loaded = truckRuns(data.shipments, week, data.warehouses, data.regions).reduce((n, r) => n + r.parcels, 0);
      expect(loaded).toBe(data.shipments.filter((s) => s.week === week).reduce((n, s) => n + s.parcels, 0));
    }
  });
  it('unload stop by stop and end empty', () => {
    const run = truckRuns(data.shipments, busiestWeek(data.shipments), data.warehouses, data.regions)[0];
    const loads: number[] = [];
    for (let d = 0; d < 5000; d += 5) {
      const state = truckAt(run, d);
      if (state.heading === 'warehouse' && state.onBoard === 0) break;
      loads.push(state.onBoard);
    }
    expect(loads[0]).toBe(run.parcels);
    expect(loads).toEqual([...loads].sort((a, b) => b - a));
  });
});

describe('forecast and reorder', () => {
  it('weekly totals add up to the daily forecast', () => {
    const rows = series(data.forecast, 'HAM', categories(data.forecast, 'HAM')[0]);
    expect(rows.length).toBeGreaterThan(0);
    expect(weeklyTotals(rows).reduce((n, w) => n + w.qty, 0)).toBeCloseTo(rows.reduce((n, r) => n + r.finalQty, 0));
  });
  it('finds the Monday', () => {
    expect(mondayOf('2025-12-21')).toBe('2025-12-15');
    expect(mondayOf('2025-12-15')).toBe('2025-12-15');
  });
  it('orders up to max only at or below the reorder point', () => {
    const row = { ...data.reorder[0], onHand: 5 };
    expect(orderQty(row, 5, 12)).toBe(7);
    expect(orderQty(row, 4, 12)).toBe(0);
  });
});

describe('write-back adapter', () => {
  it('enforces the table constraints', () => {
    expect(validate.reorderPolicy({ warehouse_code: 'HAM', material_id: 'x', safety_stock: 5, reorder_point: 4, max_stock: 9, note: null })).toMatch(/safety/);
    expect(validate.forecastOverride({ category_code: 'toys', warehouse_code: 'HAM', week_start: '2025-12-16', override_qty: 1, reason: 'r' })).toMatch(/Monday/);
  });
  it('never claims to have saved in demo mode', async () => {
    const result = await demoWriteBack.deliveryFlag({ order_id: 'a', flag_type: 'INVESTIGATE', comment: null });
    expect(result.saved).toBe(false);
  });
});
