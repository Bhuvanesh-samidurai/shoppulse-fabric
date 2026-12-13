/**
 * Live write-back (#161): the adapter over DE1's User Data Function `udf_writeback` (#166).
 * The browser calls it with the signed-in user's Entra token, so `changed_by` is that person.
 * A Rayfin Function can't: deployed functions call out as the app identity.
 */
import { validate, type SaveResult, type WriteBack } from './writeback';

export interface UdfTarget { workspaceId: string; itemId: string }

const SAVED = 'Saved to the Dev database. The figures here are a sample and do not change.';

export function createUdfWriteBack(target: UdfTarget, getToken: () => Promise<string>, send: typeof fetch = (...a) => fetch(...a)): WriteBack {
  const base = `https://api.fabric.microsoft.com/v1/workspaces/${target.workspaceId}/userDataFunctions/${target.itemId}/functions`;

  /** Resolves only when the function says the row was saved; every other outcome throws its message. */
  async function invoke(name: string, error: string | null, parameters: Record<string, string | number>): Promise<SaveResult> {
    if (error) throw new Error(error);
    const response = await send(`${base}/${name}/invoke`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${await getToken()}`, 'Content-Type': 'application/json' },
      body: JSON.stringify(parameters),
    });
    const body = await response.json().catch(() => null);
    if (response.ok && body?.status === 'Succeeded' && body.output?.saved === true) return { saved: true, message: SAVED };
    const reason = body?.output?.message ?? body?.errors?.[0]?.message ?? body?.message ?? `HTTP ${response.status}`;
    throw new Error(`Not saved: ${reason}`);
  }

  // The function's parameters are camelCase (Fabric rejects underscores) and take "" rather than null.
  return {
    deliveryFlag: (r) => invoke('delivery_flag', validate.deliveryFlag(r),
      { orderId: r.order_id, flagType: r.flag_type, comment: r.comment ?? '' }),
    forecastOverride: (r) => invoke('forecast_override', validate.forecastOverride(r), {
      categoryCode: r.category_code, warehouseCode: r.warehouse_code, weekStart: r.week_start,
      overrideQty: r.override_qty, reason: r.reason,
    }),
    reorderPolicy: (r) => invoke('reorder_policy', validate.reorderPolicy(r), {
      warehouseCode: r.warehouse_code, materialId: r.material_id, reorderPoint: r.reorder_point,
      safetyStock: r.safety_stock, maxStock: r.max_stock, note: r.note ?? '',
    }),
  };
}
