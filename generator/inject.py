"""Anomaly injection for the replayer (owner: DE1, issue #95). Pure functions, no I/O except the CSV log.

    python -m generator.replay run --agent de1 --start 2025-08-01 --inject spike --warehouse SP01 \
        --at "2025-08-01 03:00" --factor 5 --inject-minutes 10

Works on the event list before the live run starts, so the default run (no --inject) is untouched.
- spike: adds synthetic PICK events (own order ids "INJ-...") so the warehouse sees ~factor x its normal orders per minute
  for the window. Baseline = mean distinct PICK orders per minute in the 6 h before the window, at least 1.
- drop:  removes PICK events of the window, keeping about `factor` of them (e.g. 0.1). Deterministic per event_id.
Injected windows are appended to a CSV (kind, warehouse_code, window_start, window_end, factor, added, removed) so the
detector test knows what to find. Replays are idempotent: synthetic ids come from the window, not from the clock.
"""
from __future__ import annotations

import csv
import math
import pathlib

import pandas as pd

from generator.replay import Event, _u, event_id

LOG_COLUMNS = ["agent", "kind", "warehouse_code", "window_start", "window_end", "factor", "baseline_per_min", "added", "removed"]
BASELINE_WINDOW = pd.Timedelta(hours=6)


def _picks(events: list[Event], warehouse: str) -> list[Event]:
    return [e for e in events if e.stream == "wms" and e.payload["event_type"] == "PICK" and e.payload["warehouse_code"] == warehouse]


def baseline_per_min(events: list[Event], warehouse: str, at: pd.Timestamp) -> float:
    """Mean distinct PICK orders per minute in the 6 h before `at`."""
    lo = at - BASELINE_WINDOW
    orders = {e.payload["order_id"] for e in _picks(events, warehouse) if lo <= pd.Timestamp(e.ts) < at}
    return len(orders) / (BASELINE_WINDOW.total_seconds() / 60)


def inject(events: list[Event], kind: str, warehouse: str, at: pd.Timestamp, factor: float, minutes: int) -> tuple[list[Event], dict]:
    """Return (events with the anomaly applied, log row). Events outside the window are never touched."""
    if kind not in ("spike", "drop"):
        raise ValueError(kind)
    if minutes < 1:
        raise ValueError("minutes must be >= 1")
    if kind == "spike" and factor <= 1:
        raise ValueError("spike factor must be > 1")
    if kind == "drop" and not 0 <= factor < 1:
        raise ValueError("drop factor must be in [0, 1)")
    end = at + pd.Timedelta(minutes=minutes)
    picks = _picks(events, warehouse)
    if not picks:
        raise ValueError(f"no PICK events for warehouse {warehouse}")
    base = baseline_per_min(events, warehouse, at)
    row = {"kind": kind, "warehouse_code": warehouse, "window_start": at.isoformat(), "window_end": end.isoformat(),
           "factor": factor, "baseline_per_min": round(base, 4), "added": 0, "removed": 0}
    if kind == "drop":
        gone = {e.payload["event_id"] for e in picks
                if at <= pd.Timestamp(e.ts) < end and _u("drop|" + e.payload["event_id"]) >= factor}
        row["removed"] = len(gone)
        return [e for e in events if not (e.stream == "wms" and e.payload["event_id"] in gone)], row
    per_min = math.ceil(max(base, 1.0) * (factor - 1))
    template = picks[0].payload  # a real product of this warehouse, so the synthetic pick looks like any other
    added = []
    for m in range(minutes):
        ts = at + pd.Timedelta(minutes=m, seconds=30)
        for i in range(per_min):
            oid = f"INJ-{warehouse}-{at:%Y%m%dT%H%M}-{m:03d}-{i:03d}"
            added.append(Event("wms", {**template, "event_id": event_id(oid, 1, "PICK"), "event_type": "PICK", "event_ts": ts,
                                       "order_id": oid, "item_no": 1, "quantity": 1, "reason_code": None, "event_date": ts.date()}))
    row["added"] = len(added)
    return sorted(events + added, key=lambda e: e.ts), row


def append_log(path: pathlib.Path, agent: str, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_COLUMNS)
        if new:
            w.writeheader()
        w.writerow({"agent": agent, **row})
