"""Generate fabric/bi/rtd_shoppulse.KQLDashboard (Real-Time Dashboard on kqldb_shoppulse, issue #75).

Run from the repo root:  python fabric/bi/tools/gen_rtd.py
Ids are uuid5 (stable across runs, so diffs stay small). The data source points at the Dev KQL database;
fabric/bi/parameter.yml swaps cluster URI and database id per environment at deploy time.
"""
import json
import pathlib
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[3]
OUT = ROOT / "fabric" / "bi" / "rtd_shoppulse.KQLDashboard"
NS = uuid.UUID("6f1b3c1e-75a0-4d0e-9c1a-0b5e5d7a7075")
DEV_CLUSTER = "https://trd-eu4v2wu3rjhjq9a937.z8.kusto.fabric.microsoft.com"  # eh_shoppulse, shoppulse-data-dev
DEV_DB = "bb6dabd5-efa6-47dc-8a98-b31be3bea698"  # kqldb_shoppulse, shoppulse-data-dev


def uid(name):
    return str(uuid.uuid5(NS, name))


# Every tile dedups on event_id (a replayed window can land in KQL twice) and filters on ingestion time:
# event_ts is replay time, so "last 24 h" means "ingested in the last 24 h".
WMS = "wms_event | where ingestion_time() between (_startTime .. _endTime) | summarize arg_max(ingestion_time(), *) by event_id"
CAR = "carrier_event | where ingestion_time() between (_startTime .. _endTime) | summarize arg_max(ingestion_time(), *) by event_id"
TIME = ["_startTime", "_endTime"]

# (key, title, visual, layout x, y, w, h, KQL, used variables)
TILES = [
    ("events", "Events in range", "stat", 0, 0, 4, 4,
     f"union ({WMS}), ({CAR}) | summarize Events = count()", TIME),
    ("live15", "Events ingested, last 15 min", "stat", 4, 0, 4, 4,
     "union wms_event, carrier_event | where ingestion_time() > ago(15m) | summarize Events = count_distinct(event_id)", []),
    ("late", "Late shipments", "stat", 8, 0, 4, 4,
     f"{CAR} | where isnotempty(delay_reason) | summarize Shipments = dcount(tracking_id)", TIME),
    ("perminute", "Events per minute by stream (event time)", "timechart", 0, 4, 24, 7,
     (f"union ({WMS} | extend Stream = 'warehouse'), ({CAR} | extend Stream = 'carrier') "
     "| summarize Events = count() by Stream, bin(event_ts, 1m) | order by event_ts asc"), TIME),
    ("openpicks", "Open picks per warehouse (picked or packed, not shipped)", "column", 0, 11, 8, 7,
     (f"{WMS} | where event_type in ('PICK', 'PACK', 'SHIP') "
     "| summarize arg_max(event_ts, event_type) by order_id, item_no, warehouse_code "
     "| where event_type != 'SHIP' | summarize ['Open picks'] = count() by Warehouse = warehouse_code | order by ['Open picks'] desc"), TIME),
    ("funnel", "Carrier status funnel (latest status per shipment)", "bar", 8, 11, 8, 7,
     (f"{CAR} | summarize arg_max(event_ts, status) by tracking_id | summarize Shipments = count() by Status = status "
     "| extend Step = case(Status == 'LABEL_CREATED', 1, Status == 'PICKED_UP', 2, Status == 'IN_TRANSIT', 3, "
     "Status == 'OUT_FOR_DELIVERY', 4, Status == 'DELIVERED', 5, 9) | order by Step asc | project Status, Shipments"), TIME),
    ("delays", "Late deliveries by reason and carrier", "table", 16, 11, 8, 7,
     (f"{CAR} | where isnotempty(delay_reason) | summarize Shipments = dcount(tracking_id), Events = count() "
     "by Reason = delay_reason, Carrier = carrier_code | order by Shipments desc"), TIME),
    ("anomalies", "Event anomalies (series_decompose_anomalies on events per minute)", "timechart", 0, 18, 24, 7,
     (f"union ({WMS}), ({CAR}) | make-series Events = count() default = 0 on event_ts step 1m "
     "| extend Flag = series_decompose_anomalies(Events, 2.5) "
     "| mv-expand event_ts to typeof(datetime), Events to typeof(long), Flag to typeof(int) "
     "| extend Anomaly = iff(Flag != 0, Events, long(null)) | project event_ts, Events, Anomaly"), TIME),
]


def definition():
    ds, page, param = uid("ds"), uid("page-live"), uid("param-time")
    queries, tiles = [], []
    for key, title, visual, x, y, w, h, kql, used in TILES:
        q = uid(f"q-{key}")
        queries.append({"id": q, "text": kql, "usedVariables": used, "dataSource": {"kind": "inline", "dataSourceId": ds}})
        tiles.append({"id": uid(f"t-{key}"), "title": title, "pageId": page,
                      "layout": {"x": x, "y": y, "width": w, "height": h},
                      "visualType": visual, "visualOptions": {}, "queryRef": {"kind": "query", "queryId": q}})
    return {
        "schema_version": "60",
        "title": "rtd_shoppulse",
        "autoRefresh": {"enabled": True, "defaultInterval": "30s", "minInterval": "30s"},
        "baseQueries": [],
        "parameters": [{"kind": "duration", "id": param, "displayName": "Time range (ingestion)", "description": "",
                        "beginVariableName": "_startTime", "endVariableName": "_endTime",
                        "defaultValue": {"kind": "dynamic", "count": 24, "unit": "hours"},
                        "showOnPages": {"kind": "all"}}],
        "dataSources": [{"kind": "manual-kusto", "id": ds, "name": "kqldb_shoppulse", "scopeId": "kusto",
                         "clusterUri": DEV_CLUSTER, "database": DEV_DB}],
        "pages": [{"id": page, "name": "Live operations"}],
        "queries": queries,
        "tiles": tiles,
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / ".platform").write_text(json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "KQLDashboard", "displayName": "rtd_shoppulse",
                     "description": "ShopPulse live operations on kqldb_shoppulse (#75). Owner: BI."},
        "config": {"version": "2.0", "logicalId": uid("logical")}}, indent=2) + "\n", newline="\n")
    (OUT / "RealTimeDashboard.json").write_text(json.dumps(definition(), indent=2) + "\n", encoding="utf-8", newline="\n")
    print("written", OUT)


if __name__ == "__main__":
    main()
