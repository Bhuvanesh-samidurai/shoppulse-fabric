"""Fresh replay start pre-loads the shop rows it relies on (#49)."""
from __future__ import annotations

import pytest

pd = pytest.importorskip("pandas", reason="pip install -r generator/requirements.txt")
pytest.importorskip("pyarrow")

from generator.live import MILESTONES, preload_rows, tick_rows, with_receipt_products
from generator.relocate import relocate
from tests.pipelines.test_generator import TARGET, olist


@pytest.fixture(scope="module")
def full():
    return relocate(olist(80), 1.0, TARGET)


def _t0(full):
    soh = full["sales_order_header"]
    return soh["purchase_ts"].sort_values().iloc[len(soh) // 2]


def test_preload_covers_every_header_the_ticks_resend(full):
    t0 = _t0(full)
    end = full["sales_order_header"]["purchase_ts"].max() + pd.Timedelta(days=60)
    resent = tick_rows(full, t0, end)["sales_order_header"]
    before = set(resent[resent["purchase_ts"] < t0]["order_id"])
    pre = preload_rows(full, t0)
    assert before, "fixture should have orders open across t0"
    assert before <= set(pre["sales_order_header"]["order_id"])


def test_preload_keeps_foreign_keys(full):
    pre = preload_rows(full, _t0(full))
    assert set(pre["sales_order_header"]["customer_id"]) <= set(pre["customer"]["customer_id"])
    assert set(pre["sales_order_item"]["material_id"]) <= set(pre["material"]["material_id"])
    assert set(pre["sales_order_item"]["vendor_id"]) <= set(pre["vendor"]["vendor_id"])
    assert set(pre["sales_order_item"]["order_id"]) <= set(pre["sales_order_header"]["order_id"])


def test_preloaded_headers_hide_milestones_at_or_after_t0(full):
    t0 = _t0(full)
    h = preload_rows(full, t0)["sales_order_header"]
    for c in MILESTONES[1:]:
        assert not (h[c] >= t0).any(), c
    assert (h["purchase_ts"] < t0).all()


def test_opening_balance_products_are_preloaded(full):
    mat = full["material"]["material_id"].iloc[0]
    pre = preload_rows(full, _t0(full), {mat})
    assert mat in set(pre["material"]["material_id"])


def test_reviews_only_before_t0(full):
    t0 = _t0(full)
    assert (preload_rows(full, t0)["review"]["created_ts"] < t0).all()


def test_orders_reviewed_after_t0_are_preloaded(full):
    t0 = _t0(full)
    soh, rev = full["sales_order_header"], full["review"]
    later = set(rev[rev["created_ts"] >= t0]["order_id"]) & set(soh[soh["purchase_ts"] < t0]["order_id"])
    assert later <= set(preload_rows(full, t0)["sales_order_header"]["order_id"])

def test_receipt_products_are_sent_with_the_receipt(full):
    from generator.replay import Event

    mat = full["material"]["material_id"].iloc[-1]
    ts = pd.Timestamp("2025-01-01")
    ev = Event("wms", {"event_id": "x", "event_type": "GOODS_RECEIPT", "event_ts": ts, "warehouse_code": "HAM", "order_id": None,
                       "item_no": None, "material_id": mat, "quantity": 6, "reason_code": "opening_stock", "event_date": ts.date()})
    rows = with_receipt_products({"material": full["material"].iloc[0:0]}, full, [ev])
    assert list(rows["material"]["material_id"]) == [mat]
    assert with_receipt_products({}, full, []) == {}