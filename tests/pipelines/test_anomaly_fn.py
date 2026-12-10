"""fn_orders_anomalies (#95): the injector is tested offline; the function itself against the feature Eventhouse.

Live part: set ANOMALY_AGENT=de1 after the injection runs (see kql/README.md). It reads
tests/pipelines/fixtures/anomaly_injections.csv and checks that every injected window has at least one minute
flagged with the right sign (spike -> 1, drop -> -1) in the warehouse's own series.
"""
from __future__ import annotations

import csv
import os
import pathlib
import re

import pytest

pd = pytest.importorskip("pandas", reason="pip install -r generator/requirements.txt")

from generator.inject import inject
from generator.replay import Event

ROOT = pathlib.Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "pipelines" / "fixtures" / "anomaly_injections.csv"
SCHEMA = ROOT / "fabric" / "data" / "kqldb_shoppulse.KQLDatabase" / "DatabaseSchema.kql"
T0 = pd.Timestamp("2025-08-01 00:00")


def _pick(i: int, ts: pd.Timestamp, wh: str = "SP01") -> Event:
    return Event("wms", {"event_id": f"e{i}", "event_type": "PICK", "event_ts": ts, "warehouse_code": wh, "order_id": f"o{i}",
                         "item_no": 1, "material_id": "m1", "quantity": 1, "reason_code": None, "event_date": ts.date()})


def _steady(per_min: int = 2, hours: int = 8) -> list[Event]:
    return [_pick(m * 10 + i, T0 + pd.Timedelta(minutes=m, seconds=i)) for m in range(hours * 60) for i in range(per_min)]


def test_spike_adds_synthetic_picks_only_inside_the_window():
    evs = _steady()
    at = T0 + pd.Timedelta(hours=7)
    out, row = inject(evs, "spike", "SP01", at, 5, 10)
    added = [e for e in out if e.payload["order_id"].startswith("INJ-")]
    assert row["added"] == len(added) == 10 * 8  # ceil(2 * 4) per minute
    assert all(at <= e.ts < at + pd.Timedelta(minutes=10) for e in added)
    assert len(out) == len(evs) + len(added)


def test_drop_removes_most_picks_in_the_window_and_nothing_else():
    evs = _steady()
    at = T0 + pd.Timedelta(hours=7)
    out, row = inject(evs, "drop", "SP01", at, 0.1, 10)
    inside = [e for e in evs if at <= e.ts < at + pd.Timedelta(minutes=10)]
    assert 0.7 * len(inside) <= row["removed"] <= len(inside)
    assert len(out) == len(evs) - row["removed"]
    assert all(e in out for e in evs if not at <= e.ts < at + pd.Timedelta(minutes=10))


def test_injection_is_deterministic_and_other_warehouses_are_untouched():
    evs = _steady() + [_pick(99999, T0 + pd.Timedelta(hours=7, minutes=2), "SP02")]
    at = T0 + pd.Timedelta(hours=7)
    a, _ = inject(evs, "drop", "SP01", at, 0.1, 10)
    b, _ = inject(evs, "drop", "SP01", at, 0.1, 10)
    assert [e.payload["event_id"] for e in a] == [e.payload["event_id"] for e in b]
    assert any(e.payload["warehouse_code"] == "SP02" for e in a)


@pytest.mark.parametrize("kind,factor", [("spike", 0.5), ("drop", 1.5), ("other", 2)])
def test_bad_arguments_fail_loudly(kind, factor):
    with pytest.raises(ValueError):
        inject(_steady(), kind, "SP01", T0 + pd.Timedelta(hours=7), factor, 10)


def test_function_is_in_the_schema_with_the_documented_signature():
    src = SCHEMA.read_text(encoding="utf-8")
    assert "fn_orders_anomalies(lookback:timespan = 6h, threshold:real = 2.5)" in src
    assert "series_decompose_anomalies" in src and "make-series" in src
    assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", src, re.IGNORECASE)  # no hard-coded IDs


# ------------------------------------------------------------------ live, feature workspace only
def _kql(agent: str, csl: str) -> list[list]:
    import requests

    from generator.onelake import credential, workspace

    cred = credential(agent)
    api = "https://api.fabric.microsoft.com/v1"
    h = {"Authorization": "Bearer " + cred.get_token("https://api.fabric.microsoft.com/.default").token}
    ws = next(w["id"] for w in requests.get(f"{api}/workspaces", headers=h, timeout=60).json()["value"] if w["displayName"] == workspace(agent))
    db = next(d for d in requests.get(f"{api}/workspaces/{ws}/kqlDatabases", headers=h, timeout=60).json()["value"]
              if d["displayName"] == "kqldb_shoppulse")
    kt = cred.get_token("https://kusto.kusto.windows.net/.default").token
    r = requests.post(f"{db['properties']['queryServiceUri']}/v1/rest/query", headers={"Authorization": f"Bearer {kt}"},
                      json={"db": db["id"], "csl": csl}, timeout=120)
    r.raise_for_status()
    return r.json()["Tables"][0]["Rows"]


@pytest.mark.skipif(not os.environ.get("ANOMALY_AGENT"), reason="live: set ANOMALY_AGENT=<agent> after the injection runs")
def test_every_injected_window_is_flagged():
    agent = os.environ["ANOMALY_AGENT"]
    assert agent not in ("dev", "test", "prod")
    windows = list(csv.DictReader(FIXTURE.open(encoding="utf-8")))
    # Drops are optional: the 5% sample is too sparse (about 0.003 orders/min) for a per-minute detector to see one.
    assert sum(w["kind"] == "spike" for w in windows) >= 3
    threshold = float(os.environ.get("ANOMALY_THRESHOLD", "2.5"))
    last = pd.Timestamp(_kql(agent, "wms_event | summarize max(event_ts)")[0][0]).tz_localize(None)
    lookback_h = int((last - min(pd.Timestamp(w["window_start"]) for w in windows)).total_seconds() // 3600) + 2
    rows = _kql(agent, f"fn_orders_anomalies({lookback_h}h, {threshold})")
    series = pd.DataFrame(rows, columns=["ts", "warehouse_code", "orders", "baseline", "score", "flag"])
    series["ts"] = pd.to_datetime(series["ts"]).dt.tz_localize(None)
    missed = []
    for w in windows:
        sign = 1 if w["kind"] == "spike" else -1
        s = series[(series["warehouse_code"] == w["warehouse_code"]) & (series["ts"] >= pd.Timestamp(w["window_start"]))
                   & (series["ts"] < pd.Timestamp(w["window_end"]))]
        if not (s["flag"] == sign).any():
            missed.append((w["kind"], w["warehouse_code"], w["window_start"]))
    assert not missed, f"injected windows not flagged at threshold {threshold}: {missed}"
