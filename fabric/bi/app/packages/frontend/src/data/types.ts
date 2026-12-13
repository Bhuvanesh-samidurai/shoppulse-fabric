export interface Warehouse {
  code: string; name: string; city: string; lat: number; lon: number;
  orders: number; delivered: number; in_warehouse: number; on_the_road: number;
  on_time_pct: number | null; otif_pct: number | null; pick_to_ship_hours: number | null;
  stock_on_hand: number | null;
}
export interface Region { code: string; name: string; lat: number; lon: number }
export interface Shipment { warehouse: string; carrier: string; week: string; region: string; parcels: number }
export interface RiskOrder {
  orderId: string; status: string; warehouse: string; carrier: string; region: string;
  promisedDateKey: number; lateProbability: number; riskBand: 'low' | 'medium' | 'high';
  topFactor: string | null; scoredAt: string;
}
export interface ForecastRow {
  warehouse: string; category: string; dateKey: number; forecastQty: number; finalQty: number; scoredAt: string;
}
export interface ReorderRow {
  warehouse: string; productId: string; category: string; onHand: number; reorderPoint: number;
  safetyStock: number; maxStock: number | null; recommendedQty: number; avgDailyDemand: number; asOfDateKey: number;
}
export interface Order {
  id: string; date: string; warehouse: string; carrier: string; region: string; status: string;
  category: string | null; items: number | null; gross: number | null; net: number | null; freight: number | null;
  pickedTs: string | null; packedTs: string | null; shippedTs: string | null; deliveredTs: string | null;
  promisedDateKey: number | null; onTime: number | null; inFull: number | null; pickToShipHours: number | null;
  returned: number; refund: number; score: number | null; sentiment: string | null; topic: string | null;
}
export interface Decision { kind: 'flag' | 'override' | 'policy'; target: string; value: string; note: string | null; changedAt: string }
export interface AppData {
  orders: Order[];
  savedDecisions: Decision[];
  warehouses: Warehouse[];
  regions: Region[];
  mapDots: { lat: number; lon: number }[];
  shipments: Shipment[];
  riskOrders: RiskOrder[];
  forecast: ForecastRow[];
  reorder: ReorderRow[];
  meta: { lastOrderDate: string; orders: number }[];
}
