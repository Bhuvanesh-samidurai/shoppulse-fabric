/** Filtering and KPIs over the order rows: pure, covered by metrics.test.ts. */
import { isoDate, mondayOf } from './shape';
import type { Order } from './types';

export interface Filters { days: number; warehouse: string; region: string; category: string }
export const NO_FILTERS: Filters = { days: 0, warehouse: '', region: '', category: '' };

export function addDays(date: string, days: number): string {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

const inScope = (o: Order, f: Filters) =>
  (!f.warehouse || o.warehouse === f.warehouse) && (!f.region || o.region === f.region) && (!f.category || o.category === f.category);

/** Orders in the selected period and, when a period is chosen, in the period of the same length before it. */
export function select(orders: Order[], f: Filters, lastDate: string): { current: Order[]; previous: Order[] | null } {
  const rows = orders.filter((o) => inScope(o, f));
  if (!f.days) return { current: rows, previous: null };
  const from = addDays(lastDate, -f.days);
  const before = addDays(from, -f.days);
  return {
    current: rows.filter((o) => o.date > from && o.date <= lastDate),
    previous: rows.filter((o) => o.date > before && o.date <= from),
  };
}

const sum = (rows: Order[], pick: (o: Order) => number | null) => rows.reduce((n, o) => n + (pick(o) ?? 0), 0);
/** Average over the rows where the value is known; null when none is. */
const avg = (rows: Order[], pick: (o: Order) => number | null) => {
  const known = rows.map(pick).filter((v): v is number => v !== null);
  return known.length ? known.reduce((a, b) => a + b, 0) / known.length : null;
};

export function kpis(rows: Order[]) {
  const sales = sum(rows, (o) => o.gross);
  const items = sum(rows, (o) => o.items);
  return {
    orders: rows.length,
    sales,
    net: sum(rows, (o) => o.net),
    freight: sum(rows, (o) => o.freight),
    orderValue: rows.length ? sales / rows.length : null,
    onTime: avg(rows, (o) => o.onTime),
    inFull: avg(rows, (o) => o.inFull),
    pickToShip: avg(rows, (o) => o.pickToShipHours),
    returnRate: items ? sum(rows, (o) => o.returned) / items : null,
    refunds: sum(rows, (o) => o.refund),
    reviewScore: avg(rows, (o) => o.score),
  };
}

/** Relative change against the previous period; null when there is nothing to compare with. */
export function change(now: number | null, before: number | null | undefined): number | null {
  return now === null || !before ? null : now / before - 1;
}

export function groupSum(rows: Order[], key: (o: Order) => string | null, value: (o: Order) => number) {
  const out = new Map<string, number>();
  for (const o of rows) {
    const k = key(o);
    if (k) out.set(k, (out.get(k) ?? 0) + value(o));
  }
  return [...out].map(([label, v]) => ({ label, value: v })).sort((a, b) => b.value - a.value);
}

/** Weekly totals in date order, weeks without orders included as 0. */
export function weekly(rows: Order[], value: (o: Order) => number) {
  if (!rows.length) return [];
  const totals = new Map<string, number>();
  for (const o of rows) totals.set(mondayOf(o.date), (totals.get(mondayOf(o.date)) ?? 0) + value(o));
  const keys = [...totals.keys()].sort();
  const out: { label: string; value: number }[] = [];
  for (let w = keys[0]; w <= keys[keys.length - 1]; w = addDays(w, 7)) out.push({ label: w, value: totals.get(w) ?? 0 });
  return out;
}

export const STEPS = ['Ordered', 'Picked', 'Packed', 'Shipped', 'Delivered'] as const;
/** The time of each step of an order, null where the data has none. */
export const progress = (o: Order) => [o.date, o.pickedTs, o.packedTs, o.shippedTs, o.deliveredTs];

/** Delivered after the promised date, or still open although the promised date has passed at the last data day. */
export function isDelayed(o: Order, lastDate: string): boolean {
  if (o.status === 'delivered') return o.onTime === 0;
  if (o.status === 'canceled' || o.status === 'returned' || !o.promisedDateKey) return false;
  return isoDate(o.promisedDateKey) < lastDate;
}

/** Days past the promised date (to delivery, or to the last data day while open); null when not delayed. */
export function daysLate(o: Order, lastDate: string): number | null {
  if (!isDelayed(o, lastDate) || !o.promisedDateKey) return null;
  const end = o.status === 'delivered' && o.deliveredTs ? o.deliveredTs.slice(0, 10) : lastDate;
  return Math.max(0, Math.round((Date.parse(end) - Date.parse(isoDate(o.promisedDateKey))) / 86_400_000));
}

/** The source data has no product names, so a product is named by its category. */
export function productName(category: string | null): string {
  if (!category || category === 'unknown') return 'Not in the data';
  const text = category.replaceAll('_', ' ').replace(/\bfashio\b/, 'fashion').replace('costruction', 'construction');
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function toCsv(rows: object[]): string {
  if (!rows.length) return '';
  const cols = Object.keys(rows[0]);
  // A leading = + - @ would run as a formula in a spreadsheet.
  const cell = (v: unknown) => {
    const s = v === null || v === undefined ? '' : String(v);
    return `"${(typeof v === 'string' && /^[=+\-@]/.test(s) ? `'${s}` : s).replaceAll('"', '""')}"`;
  };
  return [cols.join(','), ...rows.map((r) => cols.map((c) => cell((r as Record<string, unknown>)[c])).join(','))].join('\n');
}
