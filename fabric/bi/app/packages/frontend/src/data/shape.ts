/** Pure data shaping: no DOM, covered by shape.test.ts. */
import type { ForecastRow, Region, ReorderRow, Shipment, Warehouse } from './types';

export interface Point { x: number; y: number }

/** Simple equirectangular projection for Germany, 1 degree of latitude = 90 units. */
export function project(lat: number, lon: number): Point {
  return { x: (lon - 5.6) * 90 * Math.cos((51 * Math.PI) / 180), y: (55.2 - lat) * 90 };
}

export interface Stop extends Point { region: string; parcels: number }
export interface TruckRun {
  id: string; warehouse: string; carrier: string; parcels: number; home: Point; stops: Stop[];
}

const distance = (a: Point, b: Point) => Math.hypot(a.x - b.x, a.y - b.y);

export function weeks(shipments: Shipment[]): string[] {
  return [...new Set(shipments.map((s) => s.week))].sort();
}

export function busiestWeek(shipments: Shipment[]): string {
  const totals = new Map<string, number>();
  for (const s of shipments) totals.set(s.week, (totals.get(s.week) ?? 0) + s.parcels);
  return [...totals].sort((a, b) => b[1] - a[1] || b[0].localeCompare(a[0]))[0]?.[0] ?? '';
}

/** One truck per warehouse and carrier in a week; stops in nearest-first order (illustrative route). */
export function truckRuns(shipments: Shipment[], week: string, warehouses: Warehouse[], regions: Region[]): TruckRun[] {
  const regionByName = new Map(regions.map((r) => [r.name, r]));
  const groups = new Map<string, Shipment[]>();
  for (const s of shipments.filter((x) => x.week === week)) {
    const key = `${s.warehouse}|${s.carrier}`;
    groups.set(key, [...(groups.get(key) ?? []), s]);
  }
  const runs: TruckRun[] = [];
  for (const [key, rows] of [...groups].sort(([a], [b]) => a.localeCompare(b))) {
    const [warehouse, carrier] = key.split('|');
    const depot = warehouses.find((w) => w.code === warehouse);
    if (!depot) continue;
    const home = project(depot.lat, depot.lon);
    const open: Stop[] = rows.flatMap((r) => {
      const region = regionByName.get(r.region);
      return region ? [{ ...project(region.lat, region.lon), region: r.region, parcels: r.parcels }] : [];
    });
    const stops: Stop[] = [];
    let here: Point = home;
    while (open.length) {
      open.sort((a, b) => distance(here, a) - distance(here, b));
      here = open[0];
      stops.push(open.shift()!);
    }
    runs.push({ id: key, warehouse, carrier, home, stops, parcels: stops.reduce((n, s) => n + s.parcels, 0) });
  }
  return runs;
}

export interface TruckState { x: number; y: number; onBoard: number; heading: string; dropped: { region: string; parcels: number } | null }

const DWELL = 40; // distance units spent standing at a stop while unloading

/** Position of a truck after driving `travelled` units; loops home -> stops -> home. */
export function truckAt(run: TruckRun, travelled: number): TruckState {
  const points: Point[] = [run.home, ...run.stops, run.home];
  const legs = points.slice(1).map((p, i) => distance(points[i], p));
  const total = legs.reduce((a, b) => a + b, 0) + DWELL * run.stops.length;
  let d = total ? travelled % total : 0;
  let onBoard = run.parcels;
  for (let i = 0; i < legs.length; i++) {
    const from = points[i];
    const to = points[i + 1];
    const stop = run.stops[i];
    if (d <= legs[i]) {
      const f = legs[i] ? d / legs[i] : 1;
      return { x: from.x + (to.x - from.x) * f, y: from.y + (to.y - from.y) * f, onBoard, heading: stop?.region ?? 'warehouse', dropped: null };
    }
    d -= legs[i];
    if (stop) {
      onBoard -= stop.parcels;
      if (d <= DWELL) return { x: to.x, y: to.y, onBoard, heading: stop.region, dropped: { region: stop.region, parcels: stop.parcels } };
      d -= DWELL;
    }
  }
  return { ...run.home, onBoard, heading: 'warehouse', dropped: null };
}

export function categories(rows: ForecastRow[], warehouse: string): string[] {
  const totals = new Map<string, number>();
  for (const r of rows) if (r.warehouse === warehouse) totals.set(r.category, (totals.get(r.category) ?? 0) + r.finalQty);
  return [...totals].sort((a, b) => b[1] - a[1]).map(([c]) => c);
}

/** Forecast days of one category, or of the whole warehouse when no category is chosen. */
export function series(rows: ForecastRow[], warehouse: string, category: string): ForecastRow[] {
  const days = new Map<number, ForecastRow>();
  for (const r of rows) {
    if (r.warehouse !== warehouse || (category && r.category !== category)) continue;
    const day = days.get(r.dateKey);
    days.set(r.dateKey, day ? { ...day, category, forecastQty: day.forecastQty + r.forecastQty, finalQty: day.finalQty + r.finalQty } : { ...r });
  }
  return [...days.values()].sort((a, b) => a.dateKey - b.dateKey);
}

export function isoDate(dateKey: number): string {
  const s = String(dateKey);
  return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}`;
}

/** Monday of the ISO week of a yyyy-mm-dd date. */
export function mondayOf(date: string): string {
  const d = new Date(`${date}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
  return d.toISOString().slice(0, 10);
}

export interface Week { start: string; qty: number; days: number }
export function weeklyTotals(rows: ForecastRow[]): Week[] {
  const out = new Map<string, Week>();
  for (const r of rows) {
    const start = mondayOf(isoDate(r.dateKey));
    const week = out.get(start) ?? { start, qty: 0, days: 0 };
    week.qty += r.finalQty;
    week.days += 1;
    out.set(start, week);
  }
  return [...out.values()].sort((a, b) => a.start.localeCompare(b.start));
}

/** Rule check for a reorder policy preview: order up to max once stock is at or below the reorder point. */
export function orderQty(row: ReorderRow, reorderPoint: number, maxStock: number): number {
  return row.onHand <= reorderPoint ? Math.max(0, maxStock - row.onHand) : 0;
}
