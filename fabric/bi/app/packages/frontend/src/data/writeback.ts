/**
 * The plug-in point for write-back (#161). One method per wb.* table (sql/02_writeback_temporal.sql),
 * parameters named like the columns. `changed_by` is not passed: the backend takes it from the signed-in user.
 * Swap `demoWriteBack` for a client of DE1's User Data Function once it exists.
 */
import { mondayOf } from './shape';

export const FLAG_TYPES = ['INVESTIGATE', 'CUSTOMER_CONTACTED', 'CARRIER_CLAIM', 'RESOLVED'] as const;
export type FlagType = (typeof FLAG_TYPES)[number];

export interface DeliveryFlag { order_id: string; flag_type: FlagType; comment: string | null }
export interface ForecastOverride {
  category_code: string; warehouse_code: string; week_start: string; override_qty: number; reason: string;
}
export interface ReorderPolicy {
  warehouse_code: string; material_id: string; reorder_point: number; safety_stock: number; max_stock: number; note: string | null;
}

export interface SaveResult { saved: boolean; message: string }
export interface WriteBack {
  deliveryFlag(row: DeliveryFlag): Promise<SaveResult>;
  forecastOverride(row: ForecastOverride): Promise<SaveResult>;
  reorderPolicy(row: ReorderPolicy): Promise<SaveResult>;
}

const count = (n: number) => Number.isInteger(n) && n >= 0;

/** The same rules as the CHECK constraints of the tables. Returns a message, or null when valid. */
export const validate = {
  deliveryFlag(r: DeliveryFlag): string | null {
    return FLAG_TYPES.includes(r.flag_type) ? null : 'Unknown flag type.';
  },
  forecastOverride(r: ForecastOverride): string | null {
    if (!count(r.override_qty)) return 'Quantity must be a whole number, 0 or more.';
    if (mondayOf(r.week_start) !== r.week_start) return 'Week start must be a Monday.';
    return r.reason.trim() ? null : 'Give a reason.';
  },
  reorderPolicy(r: ReorderPolicy): string | null {
    if (![r.safety_stock, r.reorder_point, r.max_stock].every(count)) return 'Levels must be whole numbers, 0 or more.';
    if (r.reorder_point < r.safety_stock) return 'Reorder point must be at least the safety stock.';
    return r.max_stock < r.reorder_point ? 'Max stock must be at least the reorder point.' : null;
  },
};

const demo = async (error: string | null): Promise<SaveResult> => {
  if (error) throw new Error(error);
  return { saved: false, message: 'Demo, not saved: the write-back backend is not built yet.' };
};

export const demoWriteBack: WriteBack = {
  deliveryFlag: (r) => demo(validate.deliveryFlag(r)),
  forecastOverride: (r) => demo(validate.forecastOverride(r)),
  reorderPolicy: (r) => demo(validate.reorderPolicy(r)),
};
