"""Stock receipts for the WMS stream (owner: DE1, issue #38).

The order-driven events (generator/replay.py) only take stock out (PICK) or bring a little back
(RETURN_RECEIPT), so stock per warehouse x product would go negative. This module adds GOODS_RECEIPT
events with a simple, deterministic (s, S) policy per warehouse x product:

- Opening stock: S units arrive one day before the pair's first movement in the dataset.
- Replenishment: when on-hand falls to the reorder point s or below, an order for (S - on-hand) units is
  placed and arrives after a lead time of 1-3 days (deterministic per pair and receipt).
- Expedite: if a pick would take on-hand below zero before that delivery, the delivery is moved to one minute
  before the pick (and if nothing is on order, an emergency receipt is created there).

So on-hand is >= 0 at every moment over the whole dataset. Receipt event_id = uuid5(warehouse|material|
GOODS_RECEIPT|n), n = receipt number of that pair, so replays stay idempotent.

A live replay that starts mid-history (`replay run --start T0`) also sends one opening-balance
GOODS_RECEIPT per pair at T0 with the simulated on-hand at that moment, because the earlier receipts are
never sent. Downstream stock (Silver wms_movement -> Gold fact_stock_snapshot) is then >= 0 from T0 on.
"""
from __future__ import annotations

from collections import defaultdict

import pandas as pd

from generator.replay import Event, _u, event_id

ORDER_UP_TO = 6       # S
REORDER_POINT = 1     # s
SIGN = {"GOODS_RECEIPT": 1, "RETURN_RECEIPT": 1, "PICK": -1, "STOCK_ADJUST": -1, "PACK": 0, "SHIP": 0}


def _receipt(wh: str, mat: str, n: int, ts: pd.Timestamp, qty: int, reason: str) -> Event:
    return Event("wms", {"event_id": event_id(wh, mat, "GOODS_RECEIPT", n), "event_type": "GOODS_RECEIPT", "event_ts": ts,
                         "warehouse_code": wh, "order_id": None, "item_no": None, "material_id": mat, "quantity": int(qty),
                         "reason_code": reason, "event_date": ts.date()})


def stock_events(events: list[Event]) -> list[Event]:
    """GOODS_RECEIPT events that keep on-hand >= 0 for every warehouse x product moved by `events`."""
    moves: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for e in events:
        p = e.payload
        if e.stream == "wms" and SIGN.get(p["event_type"], 0) != 0:
            moves[(p["warehouse_code"], p["material_id"])].append(p)
    out: list[Event] = []
    for (wh, mat), ms in sorted(moves.items()):
        ms.sort(key=lambda p: (p["event_ts"], -SIGN[p["event_type"]]))  # same instant: additions first
        n = 0

        def receive(ts, qty, reason, wh=wh, mat=mat):
            nonlocal n
            n += 1
            out.append(_receipt(wh, mat, n, ts, qty, reason))
            return qty

        on_hand = receive(ms[0]["event_ts"] - pd.Timedelta(days=1), ORDER_UP_TO, "opening_stock")
        pending = None  # (arrival ts, qty)
        for p in ms:
            ts, delta = p["event_ts"], SIGN[p["event_type"]] * p["quantity"]
            if pending and pending[0] <= ts:
                on_hand += receive(pending[0], pending[1], "replenishment")
                pending = None
            if on_hand + delta < 0:
                just_before = ts - pd.Timedelta(minutes=1)
                if pending:
                    on_hand += receive(just_before, pending[1], "replenishment_expedited")
                    pending = None
                if on_hand + delta < 0:
                    on_hand += receive(just_before, ORDER_UP_TO - (on_hand + delta), "replenishment_emergency")
            on_hand += delta
            if on_hand <= REORDER_POINT and pending is None:
                lead = pd.Timedelta(hours=24 + 48 * _u(f"lead|{wh}|{mat}|{n}"))
                pending = (ts + lead, ORDER_UP_TO - on_hand)
        if pending:
            receive(pending[0], pending[1], "replenishment")
    return out


def with_stock(events: list[Event]) -> list[Event]:
    """Order events plus their stock receipts, in time order."""
    return sorted(events + stock_events(events), key=lambda e: e.ts)


def on_hand(events: list[Event], before: pd.Timestamp | None = None) -> dict[tuple[str, str], int]:
    """On-hand per warehouse x product from the WMS events with event_ts < before (all if None)."""
    stock: dict[tuple[str, str], int] = defaultdict(int)
    for e in events:
        p = e.payload
        if e.stream == "wms" and (before is None or p["event_ts"] < before):
            stock[(p["warehouse_code"], p["material_id"])] += SIGN.get(p["event_type"], 0) * p["quantity"]
    return dict(stock)


def opening_events(events: list[Event], t0: pd.Timestamp) -> list[Event]:
    """One GOODS_RECEIPT per warehouse x product at t0 with the on-hand at t0 (for a replay starting at t0)."""
    out = []
    for (wh, mat), qty in sorted(on_hand(events, t0).items()):
        if qty > 0:
            out.append(Event("wms", {"event_id": event_id(wh, mat, "OPENING_BALANCE", t0.isoformat()), "event_type": "GOODS_RECEIPT",
                                     "event_ts": t0, "warehouse_code": wh, "order_id": None, "item_no": None, "material_id": mat,
                                     "quantity": int(qty), "reason_code": "opening_balance", "event_date": t0.date()}))
    return out
