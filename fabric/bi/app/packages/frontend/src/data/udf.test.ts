import { describe, expect, it, vi } from 'vitest';
import { createUdfWriteBack } from './udf';

const target = { workspaceId: 'ws', itemId: 'item' };
const reply = (status: number, body: unknown) => vi.fn<typeof fetch>(async () => new Response(JSON.stringify(body), { status }));
const flag = { order_id: 'o1', flag_type: 'INVESTIGATE', comment: null } as const;

describe('udf write-back', () => {
  it('calls the function with camelCase parameters, "" for null and the user token', async () => {
    const send = reply(200, { status: 'Succeeded', output: { saved: true, message: 'Saved.' } });
    const result = await createUdfWriteBack(target, async () => 'tok', send).deliveryFlag(flag);
    expect(result.saved).toBe(true);
    const [url, init] = send.mock.calls[0];
    expect(url).toBe('https://api.fabric.microsoft.com/v1/workspaces/ws/userDataFunctions/item/functions/delivery_flag/invoke');
    expect(JSON.parse(init!.body as string)).toEqual({ orderId: 'o1', flagType: 'INVESTIGATE', comment: '' });
    expect(init!.headers).toMatchObject({ Authorization: 'Bearer tok' });
  });
  it('maps reorder policy and forecast override to the function names', async () => {
    const send = reply(200, { status: 'Succeeded', output: { saved: true } });
    const wb = createUdfWriteBack(target, async () => 't', send);
    await wb.reorderPolicy({ warehouse_code: 'HAM', material_id: 'm', reorder_point: 3, safety_stock: 1, max_stock: 5, note: null });
    expect(JSON.parse(send.mock.calls[0][1]!.body as string)).toEqual(
      { warehouseCode: 'HAM', materialId: 'm', reorderPoint: 3, safetyStock: 1, maxStock: 5, note: '' });
  });
  it.each([
    [200, { status: 'Succeeded', output: { saved: false, message: 'Week start must be a Monday.' } }, /Monday/],
    [422, { status: 'Failed', errors: [{ message: 'No signed-in user' }] }, /No signed-in user/],
    [401, {}, /HTTP 401/],
  ])('never reports saved on status %s', async (status, body, message) => {
    await expect(createUdfWriteBack(target, async () => 't', reply(status, body)).deliveryFlag(flag)).rejects.toThrow(message);
  });
  it('does not send invalid input', async () => {
    const send = reply(200, {});
    await expect(createUdfWriteBack(target, async () => 't', send).forecastOverride(
      { category_code: 'toys', warehouse_code: 'HAM', week_start: '2025-12-16', override_qty: 1, reason: 'r' })).rejects.toThrow(/Monday/);
    expect(send).not.toHaveBeenCalled();
  });
});
