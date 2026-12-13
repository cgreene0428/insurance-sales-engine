"""Operator commands.

  python -m quote_recovery.cli preflight          # mode + live-mode blockers
  python -m quote_recovery.cli check-schema       # verify mapping against HubSpot property definitions
  python -m quote_recovery.cli research-sweep     # enqueue research for monitored deals
  python -m quote_recovery.cli research <deal_id> # run research for one deal now
  python -m quote_recovery.cli quote-sent-sweep   # queue the quote-sent heads-up text for new Quote Sent deals
  python -m quote_recovery.cli work               # drain the queue once
  python -m quote_recovery.cli exceptions         # human-review queue
  python -m quote_recovery.cli dry-run-writes     # what dry-run would have written
  python -m quote_recovery.cli aircall-check      # read-only: is 866 number visible, which webhooks exist
"""
from __future__ import annotations

import argparse
import json
import sys

from .aircall import AircallAPI
from .config import cutoff_epoch
from .eligibility import exclusion_rule_properties
from .wiring import build
from .worker import work_once


def check_schema(app) -> list[str]:
    problems: list[str] = []
    m = app.mapping
    for logical, spec in m.fields.items():
        for prop in [spec["hubspot_property"], *spec.get("also_write", [])]:
            d = app.hs.get_property("deals", prop)
            if not d:
                problems.append(f"deal property {prop} ({logical}) not found")
                continue
            if spec["type"] == "enumeration":
                live = {o["value"] for o in d.get("options", [])}
                missing = set(spec.get("allowed_values", [])) - live
                if missing:
                    problems.append(f"{prop}: values {sorted(missing)} are not valid HubSpot options")
    mi = app.hs.get_property("deals", m.ctl("missing_information"))
    if mi:
        live = {o["value"] for o in mi.get("options", [])}
        for logical, spec in m.fields.items():
            if spec["missing_information_value"] not in live:
                problems.append(f"missing_information has no option '{spec['missing_information_value']}'")
    for key, spec in m.control.items():
        d = app.hs.get_property("deals", spec["name"])
        if not d:
            tag = "PROPOSED NEW - create after approval" if spec.get("proposed_new") else "MISSING"
            problems.append(f"control property {spec['name']}: {tag}")
        elif spec.get("values"):
            live = {o["value"] for o in d.get("options", [])}
            if set(spec["values"]) - live:
                problems.append(f"{spec['name']}: values {sorted(set(spec['values']) - live)} not in HubSpot")
    for prop in [m.contact["consent"], m.contact["recipient_phone"], m.contact["role"],
                 *[s["property"] for s in m.contact["opt_out_signals"]]]:
        if not app.hs.get_property("contacts", prop):
            problems.append(f"contact property {prop} not found")
    return problems


def research_sweep(app) -> int:
    m = app.mapping
    deals = app.hs.search_deals(
        [{"filters": [{"propertyName": "pipeline", "operator": "EQ", "value": m.pipeline_id},
                      {"propertyName": "dealstage", "operator": "IN", "values": sorted(m.monitored_stage_ids)}]
          + ([{"propertyName": "createdate", "operator": "GTE",
               "value": str(int(cutoff_epoch(app.settings.go_live_cutoff) * 1000))}]
             if app.settings.go_live_cutoff else [])}],
        m.deal_read_properties(exclusion_rule_properties(app.settings)), limit=500)
    for d in deals:
        app.store.enqueue("research", {"deal_id": d["id"]})
    return len(deals)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="quote_recovery")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("preflight", "check-schema", "research-sweep", "stage-watch", "quote-sent-sweep", "work", "exceptions", "dry-run-writes", "aircall-check"):
        sub.add_parser(c)
    r = sub.add_parser("research")
    r.add_argument("deal_id")
    args = ap.parse_args(argv)
    app = build()
    if args.cmd == "preflight":
        print(json.dumps({"mode": app.settings.mode, "blockers": app.settings.production_blockers(),
                          "hubspot_token_set": bool(app.settings.hubspot_access_token),
                          "aircall_token_set": bool(app.settings.aircall_webhook_token),
                          "approved_number": app.settings.approved_sms_number}, indent=2))
    elif args.cmd == "check-schema":
        problems = check_schema(app)
        print("\n".join(problems) or "schema OK")
        return 1 if any("PROPOSED" not in p for p in problems) else 0
    elif args.cmd == "stage-watch":
        from .stage_watch import check_stage_changes
        print(json.dumps(check_stage_changes(app.hs, app.store, app.mapping, app.settings), indent=2))
    elif args.cmd == "quote-sent-sweep":
        print(f"queued {app.notice.sweep()} deals for the quote-sent text")
    elif args.cmd == "research-sweep":
        print(f"enqueued {research_sweep(app)} deals")
    elif args.cmd == "research":
        print(json.dumps(app.research.run(args.deal_id), indent=2, default=str))
    elif args.cmd == "work":
        n = 0
        while (res := work_once(app)) is not None:
            n += 1
            print(json.dumps(res, default=str))
        print(f"processed {n} jobs")
    elif args.cmd == "exceptions":
        print(json.dumps(app.store.exceptions(), indent=2))
    elif args.cmd == "dry-run-writes":
        print(json.dumps(app.store.dry_run_writes(), indent=2, default=str))
    elif args.cmd == "aircall-check":
        s = app.settings
        if not (s.aircall_api_id and s.aircall_api_token):
            print("AIRCALL_API_ID / AIRCALL_API_TOKEN not set")
            return 1
        api = AircallAPI(s.aircall_api_id, s.aircall_api_token)
        n = api.find_number(s.approved_sms_number)
        print(json.dumps({"approved_number_found": bool(n), "number_id": n and n.get("id"),
                          "webhooks": [{"id": w.get("webhook_id") or w.get("id"), "url_set": bool(w.get("url")),
                                        "events": w.get("events"), "active": w.get("active")}
                                       for w in api.list_webhooks()]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
