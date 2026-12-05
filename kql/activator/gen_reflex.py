"""Generate fabric/data/rfx_shoppulse.Reflex (Activator alerts, issue #76).

Run from the repo root:  python kql/activator/gen_reflex.py [--only <key>]
Each alert is one KQL query (snapshot mode) returning exactly one row: monitor, alert (0/1), value, detail.
The rule fires once when `alert` becomes 1 (transition), and re-arms when it drops back to 0.
Git holds Dev ids and placeholders; fabric/data/parameter.yml swaps them per environment:
  DEV_WS / DEV_DB          -> workspace and kqldb_shoppulse of the target environment
  ALERT_EMAIL placeholder  -> $ENV:SHOPPULSE_ALERT_EMAIL (never committed)
  thresholds (let ... = n;) -> short values in feature workspaces for provoked tests
"""
import json
import pathlib
import sys
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "fabric" / "data" / "rfx_shoppulse.Reflex"
NS = uuid.UUID("76a1e0c2-5b1d-4f3e-9a76-0c76ac7a7076")
DEV_WS = "17e02724-7af2-4e0e-8cb3-1dde9b78afe5"  # shoppulse-data-dev
DEV_DB = "bb6dabd5-efa6-47dc-8a98-b31be3bea698"  # kqldb_shoppulse in shoppulse-data-dev
EMAIL = "shoppulse-alert-recipient@placeholder.invalid"  # replaced at deploy time from $ENV:SHOPPULSE_ALERT_EMAIL
POLL_SECONDS = 300

DEDUP = "summarize arg_max(ingestion_time(), *) by event_id"
ALERTS = {
    "microbatch": {
        "name": "Micro-batch failed",
        "subject": "ShopPulse: nb_silver_microbatch run failed",
        "headline": "The latest micro-batch run (Bronze to Silver to Gold) failed.",
        "kql": (
            "external_table('ops_run_log')\n"
            "| where target_table == 'ops.microbatch' and status in ('succeeded', 'failed')\n"
            "| summarize arg_max(started_at, status, run_id, error)\n"
            "| project monitor = 'microbatch', alert = iff(status == 'failed', 1, 0), value = iff(status == 'failed', 1.0, 0.0), "
            "detail = strcat('run ', run_id, ' started ', tostring(started_at), ' UTC: ', status, "
            "iff(status == 'failed', strcat(' - ', substring(error, 0, 300)), ''))"
        ),
    },
    "late": {
        "name": "Late-delivery spike",
        "subject": "ShopPulse: late deliveries above threshold",
        "headline": "The share of late carrier events in the last hour is above the threshold.",
        "kql": (
            "let max_late_pct = 20.0;\nlet min_events = 5;\n"
            f"let w = carrier_event | where ingestion_time() > ago(1h) | {DEDUP};\n"
            "let n = toscalar(w | count);\nlet late = toscalar(w | where isnotempty(delay_reason) | count);\n"
            "let pct = iff(n == 0, 0.0, 100.0 * late / n);\n"
            "print monitor = 'late_deliveries', alert = iff(n >= min_events and pct > max_late_pct, 1, 0), value = pct, "
            "detail = strcat(late, ' of ', n, ' carrier events in the last hour have a delay reason')"
        ),
    },
    "silence": {
        "name": "No events",
        "subject": "ShopPulse: no warehouse or carrier events",
        "headline": "No new WMS or carrier events reached KQL within the allowed quiet time.",
        "kql": (
            "let max_quiet_min = 30;\n"
            "union (wms_event | project t = ingestion_time()), (carrier_event | project t = ingestion_time())\n"
            "| summarize last_ts = max(t)\n"
            "| extend quiet = iff(isnull(last_ts), 1e6, (now() - last_ts) / 1m)\n"
            "| project monitor = 'event_flow', alert = iff(quiet > max_quiet_min, 1, 0), value = quiet, "
            "detail = strcat('last event ingested ', tostring(last_ts), ' UTC')"
        ),
    },
}


def uid(*parts):
    return str(uuid.uuid5(NS, "/".join(parts)))


def s(name, value):
    return {"name": name, "type": "string", "value": value}


def arr(name, *texts):
    return {"name": name, "type": "array", "values": [{"type": "string", "value": t} for t in texts]}


def ref(kind, entity, name=None, typ="complex"):
    r = {"kind": kind, "type": typ, "arguments": [s("entityId", entity)]}
    if name:
        r["name"] = name
    return r


def inst(template, steps):
    return json.dumps({"templateId": template, "templateVersion": "1.2.4", "steps": steps}, separators=(",", ":"))


def graph(key, a):
    c, src, ev, obj, idp, flag, val, det, rule = (uid(key, n) for n in
                                                    ("container", "source", "event", "object", "id", "alert", "value", "detail", "rule"))
    parent = {"parentContainer": {"targetUniqueIdentifier": c}}
    child = {"parentObject": {"targetUniqueIdentifier": obj}, **parent}

    def attr(eid, name, field, op):
        return {"uniqueIdentifier": eid, "type": "timeSeriesView-v1", "payload": {"name": name, **child, "definition": {
            "type": "Attribute", "instance": inst("BasicEventAttribute", [
                {"name": "EventSelectStep", "id": uid(eid, "s1"), "rows": [
                    {"name": "EventSelector", "kind": "Event", "arguments": [ref("EventReference", ev, "event")]},
                    {"name": "EventFieldSelector", "kind": "EventField", "arguments": [s("fieldName", field)]}]},
                {"name": "EventComputeStep", "id": uid(eid, "s2"), "rows": [
                    {"name": "TypeAssertion", "kind": "TypeAssertion", "arguments": [s("op", op), s("format", "")]}]}])}}}

    email = {"name": "EmailBinding", "kind": "EmailMessage", "arguments": [
        s("messageLocale", "en-us"), arr("sentTo", EMAIL), arr("copyTo"), arr("bCCTo"), arr("subject", a["subject"]),
        arr("headline", a["headline"]),
        {"name": "optionalMessage", "type": "array", "values": [ref("AttributeReference", det)]},
        {"name": "additionalInformation", "type": "array", "values": [
            {"kind": "NameReferencePair", "type": "complex", "arguments": [
                s("name", "Value"), ref("AttributeReference", val, "reference", "complexReference")]}]}]}
    return [
        {"uniqueIdentifier": c, "type": "container-v1", "payload": {"name": f"ShopPulse - {a['name']}", "type": "kqlQueries"}},
        {"uniqueIdentifier": src, "type": "kqlSource-v1", "payload": {
            "name": f"{a['name']} query", "runSettings": {"executionIntervalInSeconds": POLL_SECONDS},
            "query": {"queryString": a["kql"]},
            "eventhouseItem": {"itemId": DEV_DB, "workspaceId": DEV_WS, "itemType": "KustoDatabase"},
            "queryParameters": [],
            "metadata": {"workspaceId": DEV_WS, "measureName": "", "querySetId": "", "queryId": ""}, **parent}},
        {"uniqueIdentifier": ev, "type": "timeSeriesView-v1", "payload": {"name": f"{a['name']} events", **parent, "definition": {
            "type": "Event", "instance": inst("SourceEvent", [{"name": "SourceEventStep", "id": uid(ev, "s1"), "rows": [
                {"name": "SourceSelector", "kind": "SourceReference", "arguments": [s("entityId", src)]}]}])}}},
        {"uniqueIdentifier": obj, "type": "timeSeriesView-v1", "payload": {"name": "Monitor", **parent, "definition": {"type": "Object"}}},
        {"uniqueIdentifier": idp, "type": "timeSeriesView-v1", "payload": {"name": "monitor", **child, "definition": {
            "type": "Attribute", "instance": inst("IdentityPartAttribute", [{"name": "IdPartStep", "id": uid(idp, "s1"), "rows": [
                {"name": "TypeAssertion", "kind": "TypeAssertion", "arguments": [s("op", "Text"), s("format", "")]}]}])}}},
        attr(flag, "alert", "alert", "Number"),
        attr(val, "value", "value", "Number"),
        attr(det, "detail", "detail", "Text"),
        {"uniqueIdentifier": rule, "type": "timeSeriesView-v1", "payload": {
            "name": a["name"], "description": "ShopPulse #76; fires once when alert becomes 1. Created by: skills-for-fabric", **child,
            "definition": {"type": "Rule", "settings": {"shouldRun": True, "shouldApplyRuleOnUpdate": False}, "instance": inst("AttributeTrigger", [
                {"name": "ScalarSelectStep", "id": uid(rule, "s1"), "rows": [
                    {"name": "AttributeSelector", "kind": "Attribute", "arguments": [ref("AttributeReference", flag, "attribute")]}]},
                {"name": "ScalarDetectStep", "id": uid(rule, "s2"), "rows": [
                    {"name": "NumberBecomes", "kind": "NumberBecomes", "arguments": [
                        s("op", "BecomesGreaterThan"), {"name": "value", "type": "number", "value": 0.5}]}]},
                {"name": "ActStep", "id": uid(rule, "s3"), "rows": [email]}])}}},
    ]


def entities(only=None):
    out = []
    for key, a in ALERTS.items():
        if only in (None, key):
            out += graph(key, a)
    ids = {e["uniqueIdentifier"] for e in out}
    text = json.dumps(out)
    for e in out:  # reference integrity preflight
        p = e["payload"]
        for k in ("parentContainer", "parentObject"):
            assert p.get(k, {}).get("targetUniqueIdentifier", next(iter(ids))) in ids
    assert all(i in text for i in ids)
    return out


def main():
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / ".platform").write_text(json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Reflex", "displayName": "rfx_shoppulse", "description": "ShopPulse alerts (#76). Owner: DE1."},
        "config": {"version": "2.0", "logicalId": uid("logical")}}, indent=2) + "\n", newline="\n")
    (OUT / "ReflexEntities.json").write_text(json.dumps(entities(only), indent=2) + "\n", encoding="utf-8", newline="\n")
    print("written", OUT)


if __name__ == "__main__":
    main()
