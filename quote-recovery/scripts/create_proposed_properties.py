"""Creates the two NEW deal properties the SMS workflow gate needs.

DO NOT RUN without owner approval. Verified on 2026-12-12 that no existing
deal property serves this purpose (only Salesmsg-owned SMS fields exist).

  HUBSPOT_ACCESS_TOKEN=... python scripts/create_proposed_properties.py --confirm
"""
import os
import sys

import httpx

PROPS = [
    {"name": "sms_info_request_id", "label": "SMS Info Request ID", "type": "string", "fieldType": "text",
     "groupName": "dealinformation",
     "description": "Research run id released to the missing-info SMS workflow. Set only by the quote recovery service."},
    {"name": "sms_info_request_status", "label": "SMS Info Request Status", "type": "enumeration",
     "fieldType": "select", "groupName": "dealinformation",
     "description": "Quote recovery SMS state. Workflow 1949835438 enrolls on 'released' only.",
     "options": [{"label": l, "value": v, "displayOrder": i} for i, (v, l) in enumerate([
         ("released", "Released to SMS workflow"), ("reply_received", "Reply received"),
         ("human_review", "Needs human review"), ("completed", "Completed"),
         ("suppressed", "Suppressed (opted out)"), ("not_eligible_for_sms", "Not eligible for SMS")])]},
]

if __name__ == "__main__":
    if "--confirm" not in sys.argv:
        sys.exit("Refusing to run without --confirm (requires owner approval).")
    h = {"Authorization": f"Bearer {os.environ['HUBSPOT_ACCESS_TOKEN']}"}
    for p in PROPS:
        r = httpx.get(f"https://api.hubapi.com/crm/v3/properties/deals/{p['name']}", headers=h)
        if r.status_code == 200:
            print(f"{p['name']}: already exists, skipped")
            continue
        r = httpx.post("https://api.hubapi.com/crm/v3/properties/deals", json=p, headers=h)
        print(p["name"], r.status_code)
