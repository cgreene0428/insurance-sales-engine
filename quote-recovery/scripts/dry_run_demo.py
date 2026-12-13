"""Dry-run demonstration on synthetic records.

  python scripts/dry_run_demo.py              # scripted extractor, no network at all
  QR_DEMO_USE_CLAUDE=1 python scripts/dry_run_demo.py   # real Claude extraction on the synthetic texts

Mode is dry_run: every CRM write is recorded locally and shown, nothing is
sent to HubSpot or Aircall, and no SMS is sent.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from conftest import EXCLUDED_205, consent_history  # noqa: E402
from quote_recovery.aircall import AircallMessage  # noqa: E402
from quote_recovery.config import Mapping, Settings  # noqa: E402
from quote_recovery.extraction import ClaudeExtractor, ScriptedExtractor  # noqa: E402
from quote_recovery.hubspot import FakeHubSpot  # noqa: E402
from quote_recovery.research import StaticProvider  # noqa: E402
from quote_recovery.store import Store  # noqa: E402
from quote_recovery.wiring import build  # noqa: E402

APPROVED = "+18666941514"
A_PHONE, B_PHONE, C_PHONE = "+15045550101", "+15045550102", "+15045550103"
MSG_A = "It was built in 1998, is 2400 square feet, has a crawl space and is 2 stories."
MSG_B = "Does flood insurance cover my basement? Also it's around 1800 sq ft I think"
SCRIPTS = {
    MSG_A: {"extracted_fields": [
        {"field": "year_built", "value": "1998", "evidence": "built in 1998", "certain": True},
        {"field": "square_footage", "value": "2400", "evidence": "2400 square feet", "certain": True},
        {"field": "foundation_type", "value": "Crawl space", "evidence": "has a crawl space", "certain": True},
        {"field": "number_of_floors", "value": "2", "evidence": "2 stories", "certain": True}]},
    MSG_B: {"intent": "question", "customer_questions": ["Does flood insurance cover my basement?"],
            "extracted_fields": [{"field": "square_footage", "value": "1800", "evidence": "around 1800 sq ft",
                                  "certain": False}],
            "requires_human_review": True, "review_reason": "hedged square footage"},
}


def section(title: str) -> None:
    print("\n" + "=" * 78 + f"\n{title}\n" + "=" * 78)


def main() -> None:
    fake = FakeHubSpot()
    store = Store(":memory:")
    settings = Settings(mode="dry_run", approved_sms_number=APPROVED, excluded_sms_numbers=[EXCLUDED_205],
                        approved_consent_form_ids=["test-quote-form-guid"])
    mapping = Mapping.load()
    eff = (date.today() + timedelta(days=21)).isoformat()
    base = {"pipeline": "21474972", "dealtype": "newbusiness", "hubspot_owner_id": "167185970",
            "property_type": "Residential", "property_type_primarysecondaryrental": "Primary", "effective_date": eff}
    fake.add_contact("c-a", {"phone": A_PHONE, "sms_receiving_allowed": "true", "are_you_a_": "Current Homeowner"},
                     consent_history(A_PHONE))
    fake.add_contact("c-b", {"phone": B_PHONE, "sms_receiving_allowed": "true", "are_you_a_": "Current Homeowner"},
                     consent_history(B_PHONE))
    fake.add_contact("c-c", {"phone": C_PHONE, "sms_receiving_allowed": None, "are_you_a_": "Current Homeowner"})
    fake.add_deal("TEST-A", {**base, "dealname": "TEST A (synthetic)", "dealstage": "1457083702",
                             "purchasing_address": "100 Test Lane, Testville, LA 70000"}, ["c-a"])
    fake.add_deal("TEST-B", {**base, "dealname": "TEST B (synthetic)", "dealstage": "1457083702",
                             "purchasing_address": "200 Sample St, Testville, LA 70000"}, ["c-b"])
    fake.add_deal("TEST-C", {**base, "dealname": "TEST C (synthetic, no consent)", "dealstage": "231993213",
                             "purchasing_address": "300 Demo Rd, Testville, LA 70000"}, ["c-c"])
    fake.add_deal("TEST-D", {**base, "dealname": "TEST D (synthetic, research fills all)", "dealstage": "51423834",
                             "purchasing_address": "400 Mock Ave, Testville, LA 70000"}, ["c-c"])
    research = StaticProvider("SYNTHETIC county assessor",
                              {"400 Mock Ave, Testville, LA 70000": {"year_built": 1987, "square_footage": 1720,
                                                                     "foundation_type": "Slab", "number_of_floors": 1},
                               "200 Sample St, Testville, LA 70000": {"year_built": 2004}},
                              "https://assessor.example.test")
    use_claude = os.environ.get("QR_DEMO_USE_CLAUDE") == "1"
    extractor = ClaudeExtractor(settings, mapping) if use_claude else ScriptedExtractor(SCRIPTS)
    app = build(settings, mapping, store, fake, extractor, [research])
    # Fixed daytime clock (Wed noon Eastern) so the send window never holds the demo's texts.
    from datetime import datetime, timezone
    app.outbound.now = lambda: datetime(2026, 12, 2, 17, 0, tzinfo=timezone.utc)

    section(f"MODE: {settings.mode}  |  extractor: {'Claude ' + settings.anthropic_model if use_claude else 'scripted'}")
    section("STEP 1  Research sweep (AI research first, then release only if customer-only info remains)")
    for did in ("TEST-A", "TEST-B", "TEST-C", "TEST-D"):
        r = app.research.run(did)
        rel = r.get("release") or {}
        print(f"{did}: outcome={r['outcome']} missing={r.get('missing', [])} "
              f"released={rel.get('released')} reason={rel.get('reason', '')}")
        if rel.get("sms_preview"):
            print(f"   SMS the workflow would send:\n   \"{rel['sms_preview']}\"")

    section("STEP 2  Inbound SMS replies (synthetic)")
    cases = [
        ("TEST-A full answer", AircallMessage("message.received", "demo-1", "inbound", A_PHONE, APPROVED, MSG_A, None)),
        ("TEST-A duplicate id", None),
        ("TEST-B question + hedged", AircallMessage("message.received", "demo-2", "inbound", B_PHONE, APPROVED, MSG_B, None)),
        ("TEST-B STOP", AircallMessage("message.received", "demo-3", "inbound", B_PHONE, APPROVED, "STOP", None)),
        ("Sent to the 205 number", AircallMessage("message.received", "demo-4", "inbound", A_PHONE, EXCLUDED_205,
                                                  "hello", None)),
        ("Unknown sender", AircallMessage("message.received", "demo-5", "inbound", "+15045550199", APPROVED,
                                          "built 1990", None)),
    ]
    for label, msg in cases:
        if msg is None:
            accepted = store.record_inbound_event("message.received:demo-1", "message.received")
            print(f"{label}: redelivery of demo-1 accepted={accepted} -> duplicate dropped, not reprocessed")
            continue
        if label == "TEST-A full answer":
            store.record_inbound_event("message.received:demo-1", "message.received")
        out = app.processor.handle(msg)
        keep = {k: out[k] for k in ("outcome", "kind", "intent", "routed", "written", "missing") if k in out}
        print(f"{label}: {json.dumps(keep, default=str)}")

    section("STEP 3  What dry-run WOULD have written to HubSpot (nothing was sent)")
    for w in store.dry_run_writes():
        payload = w["payload"]
        if w["operation"] in ("create_task", "create_note"):
            payload = {k: (v[:110] + "…" if isinstance(v, str) and len(v) > 110 else v) for k, v in payload.items()}
        print(f"{w['operation']:<12} {w['object_type']:<8} {w['object_id']:<8} {json.dumps(payload, default=str)}")

    section("STEP 4  Audit trail (deal, message, property, old -> new, evidence, review status)")
    for a in store.audit_rows():
        print(f"{a['deal_id'] or '-':<8} {a['message_id'] or a['run_id'] or '-':<36} {a['property']:<32} "
              f"{a['original_value']!s:>8} -> {a['new_value']!s:<22} ev={a['evidence']!s:<22} {a['review_status']}")

    section("STEP 5  Human-review exception queue")
    for e in store.exceptions():
        print(f"{e['kind']:<26} deal={e['deal_id']} message={e['message_id']} detail={e['detail']}")

    section("CHECK  Real CRM untouched")
    print(f"writes sent to (fake) HubSpot: {len(fake.write_log)}; tasks: {len(fake.tasks)}; notes: {len(fake.notes)}")


if __name__ == "__main__":
    main()
