"""Synthetic fixtures only. No real customer data, no network."""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quote_recovery.aircall import AircallMessage  # noqa: E402
from quote_recovery.config import Mapping, Settings  # noqa: E402
from quote_recovery.extraction import ScriptedExtractor  # noqa: E402
from quote_recovery.hubspot import FakeHubSpot  # noqa: E402
from quote_recovery.research import StaticProvider  # noqa: E402
from quote_recovery.store import Store  # noqa: E402
from quote_recovery.wiring import build  # noqa: E402

APPROVED = "+18666941514"
EXCLUDED_205 = "+12055550100"   # placeholder for the excluded 205 number
FORM_ID = "test-submission-id"
CONSENT_LABEL = ("Text me about my quote. I consent to receive SMS notifications, alerts and occasional marketing "
                 "communication from The Flood Insurance Guru. Message frequency varies. Message and data rates may "
                 "apply. Reply STOP to unsubscribe at any time.")
CONSENT_TS = "2026-12-01T15:00:00.000Z"


def consent_history(phone: str, form_id: str = FORM_ID, value: str = "true", label: str = CONSENT_LABEL) -> dict:
    # Mirrors live HubSpot data: consent and phone come from different submission ids, seconds apart.
    return {
        "sms_receiving_allowed": [{"value": value, "timestamp": CONSENT_TS, "sourceType": "FORM",
                                   "sourceId": form_id, "sourceLabel": label}],
        "phone": [{"value": phone, "timestamp": "2026-12-01T14:59:14.000Z", "sourceType": "FORM",
                   "sourceId": "other-submission-id", "sourceLabel": "Phone"}],
    }


class Env:
    def __init__(self, extractor_scripts=None, providers=None, mode="sandbox"):
        self.fake = FakeHubSpot()
        self.store = Store(":memory:")
        self.extractor = ScriptedExtractor(extractor_scripts or {})
        self.settings = Settings(mode=mode, approved_sms_number=APPROVED, excluded_sms_numbers=[EXCLUDED_205],
                                 test_deal_allowlist=[],
                                 request_cooldown_hours=72)
        self.mapping = Mapping.load()
        from datetime import datetime, timezone
        self.clock = datetime(2026, 12, 2, 17, 0, tzinfo=timezone.utc)
        self.providers = providers or []
        self._rebuild()

    def _rebuild(self):
        self.app = build(self.settings, self.mapping, self.store, self.fake, self.extractor, self.providers)
        # sandbox: allow every synthetic record created by the fixtures
        self.app.hs.deal_allow = set(self.fake.deals)
        self.app.hs.contact_allow = set(self.fake.contacts)
        # Fixed clock inside the send window (Wed 2026-12-02, noon Eastern) unless a test overrides it.
        self.app.outbound.now = lambda: self.clock
        self.app.notice.now = lambda: self.clock

    def allow_all(self):
        self.app.hs.deal_allow = set(self.fake.deals)
        self.app.hs.contact_allow = set(self.fake.contacts)

    def add_deal(self, deal_id="d1", contact_id="c1", phone="+15045550101", consent=True, stage="1457083702",
                 contact_props=None, history=None, **deal_props):
        props = {"dealname": "TEST Synthetic Flood Insurance", "pipeline": "21474972", "dealstage": stage,
                 "dealtype": "newbusiness", "hubspot_owner_id": "167185970",
                 "purchasing_address": "100 Test Lane, Testville, LA 70000", "property_type": "Residential",
                 "property_type_primarysecondaryrental": "Primary",
                 "effective_date": (date.today() + timedelta(days=20)).isoformat()}
        props.update(deal_props)
        if contact_id not in self.fake.contacts:
            cp = {"phone": phone, "sms_receiving_allowed": "true" if consent else None, "are_you_a_": "Current Homeowner"}
            cp.update(contact_props or {})
            self.fake.add_contact(contact_id, cp, history if history is not None else
                                  (consent_history(phone) if consent else {}))
        self.fake.add_deal(deal_id, props, [contact_id])
        self.allow_all()
        return deal_id

    def research(self, deal_id="d1"):
        return self.app.research.run(deal_id)

    def inbound(self, body, phone="+15045550101", mid=None, our=APPROVED, event="message.received"):
        mid = mid or f"msg-{abs(hash((body, phone, len(self.store.audit_rows())))) % 10**9}"
        return self.app.processor.handle(AircallMessage(event=event, message_id=mid, direction="inbound",
                                                        external_number=phone, our_number=our, body=body,
                                                        created_at=None))

    def deal(self, deal_id="d1"):
        return self.fake.deals[deal_id]["properties"]


@pytest.fixture
def make_env():
    return Env


def provider(data):
    return StaticProvider("TEST county assessor", data, "https://assessor.example.test/record")
