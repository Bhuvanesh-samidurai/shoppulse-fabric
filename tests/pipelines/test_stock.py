"""Stock receipts keep on-hand >= 0 (#38). Pure pandas, no Fabric."""
from __future__ import annotations

import datetime as dt
import pathlib

import pytest
import yaml

pd = pytest.importorskip("pandas", reason="pip install -r generator/requirements.txt")
pytest.importorskip("pyarrow")

from generator.relocate import relocate
from generator.replay import Event, event_id, window_events
from generator.stock import (
    ORDER_UP_TO,
    SIGN,
    on_hand,
    opening_events,
    stock_events,
    with_stock,
)
from tests.pipelines.test_generator import TARGET, olist

ROOT = pathlib.Path(__file__).resolve().parents[2]
T = pd.Timestamp("2025-03-01 08:00")


@pytest.fixture(scope="module")
def events():
    return window_events(relocate(olist(), 1.0, TARGET))


def _pick(i, ts, mat="m1", wh="HAM", kind="PICK", qty=1):
    return Event("wms", {"event_id": event_id("o", i, kind), "event_type": kind, "event_ts": ts, "warehouse_code": wh,
                         "order_id": f"o{i}", "item_no": 1, "material_id": mat, "quantity": qty, "reason_code": None,
                         "event_date": ts.date()})


def _never_negative(evs):
    running: dict = {}
    wms = [e for e in evs if e.stream == "wms"]
    for e in sorted(wms, key=lambda e: (e.ts, -SIGN[e.payload["event_type"]])):  # same instant: additions first
        p = e.payload
        k = (p["warehouse_code"], p["material_id"])
        running[k] = running.get(k, 0) + SIGN[p["event_type"]] * p["quantity"]
        assert running[k] >= 0, (k, e.ts, running[k])
    return running


def test_order_events_alone_go_negative(events):
    assert any(v < 0 for v in on_hand(events).values())


def test_stock_never_negative_on_sample(events):
    _never_negative(with_stock(events))


def test_heavy_demand_is_replenished_and_expedited():
    # 30 picks of one product, 20 of them within one hour: the regular lead time (1-3 days) is too slow
    picks = [_pick(i, T + pd.Timedelta(days=i)) for i in range(10)]
    picks += [_pick(100 + i, T + pd.Timedelta(days=20, minutes=3 * i)) for i in range(20)]
    receipts = stock_events(picks)
    reasons = {r.payload["reason_code"] for r in receipts}
    assert {"opening_stock", "replenishment"} <= reasons
    assert reasons & {"replenishment_expedited", "replenishment_emergency"}
    _never_negative(picks + receipts)


def test_returns_add_stock_and_pack_ship_do_not_move_it():
    evs = [_pick(1, T), _pick(1, T + pd.Timedelta(hours=1), kind="PACK"), _pick(1, T + pd.Timedelta(hours=2), kind="SHIP"),
           _pick(1, T + pd.Timedelta(days=9), kind="RETURN_RECEIPT")]
    stock = on_hand(with_stock(evs))
    assert stock[("HAM", "m1")] == ORDER_UP_TO - 1 + 1


def test_receipts_are_deterministic_unique_and_valid(events):
    a, b = stock_events(events), stock_events(events)
    assert [e.payload for e in a] == [e.payload for e in b]
    ids = [e.payload["event_id"] for e in a]
    assert len(ids) == len(set(ids))
    assert not set(ids) & {e.payload["event_id"] for e in events}
    assert all(e.payload["quantity"] > 0 and e.payload["event_type"] == "GOODS_RECEIPT" for e in a)


def test_receipt_payload_matches_bronze_contract(events):
    d = yaml.safe_load((ROOT / "contracts/bronze/wms_event.yml").read_text(encoding="utf-8"))
    want = sorted(c["name"] for c in d["columns"] if c["name"] not in {"_ingested_at", "_source", "_batch_id"})
    for e in stock_events(events)[:5] + opening_events(with_stock(events), T):
        assert sorted(e.payload) == want


def test_replay_from_mid_history_with_opening_balance_never_negative(events):
    every = with_stock(events)
    ts = sorted(e.ts for e in every)
    t0 = ts[len(ts) // 2]
    sent = [e for e in every if e.ts >= t0] + opening_events(every, t0)
    _never_negative(sent)
    later = [e for e in every if e.ts >= t0]
    assert any(v < 0 for v in on_hand(later).values()) or not later  # without the opening it would go negative


def test_opening_balance_ids_depend_on_start(events):
    every = with_stock(events)
    t0 = min(e.ts for e in every) + pd.Timedelta(days=30)
    a, b = opening_events(every, t0), opening_events(every, t0 + dt.timedelta(days=1))
    assert {e.payload["event_id"] for e in a}.isdisjoint({e.payload["event_id"] for e in b})
    assert opening_events(every, t0)[0].payload == a[0].payload
