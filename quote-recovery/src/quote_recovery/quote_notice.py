"""Quote-sent heads-up text (owner request, 2026-12-13).

When a New Business deal moves to Quote Sent, the customer gets one text saying
the proposal was emailed and might be in their spam folder. Like the
missing-info text, this service never sends SMS itself: it sets
quote_sent_sms_status = "released" and a HubSpot workflow sends the message
from +1 866-694-1514 through Aircall.

Gates, all checked again at the moment of release:
  * New Business pipeline, and the deal is STILL in Quote Sent (a deal that has
    already moved on, e.g. to Quote Opened, gets nothing)
  * it entered Quote Sent within the last 24 hours (QR_QUOTE_NOTICE_MAX_AGE_HOURS)
  * created after the go-live cutoff, and entered Quote Sent after it
  * owner and exclusion rules, as for the missing-info text
  * exactly one insured contact with verified form consent, no opt-out or STOP
  * at most one heads-up per deal, ever
  * send window: 8am-8pm Eastern and 8am-8pm at the property address; outside
    it the release waits for the next open moment
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .config import Mapping, Settings, cutoff_epoch
from .consent import check_sms_consent, deal_role_block, select_insured_contact
from .eligibility import _rule_matches, exclusion_rule_properties
from .logging_utils import get_logger
from .phone import mask
from .send_window import candidate_zones, next_open, window_open

log = get_logger(__name__)

KIND = "quote_sent"


class QuoteSentNotice:
    def __init__(self, hs: Any, store: Any, settings: Settings, mapping: Mapping):
        self.hs, self.store, self.settings, self.mapping = hs, store, settings, mapping
        self.now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)

    @property
    def status_prop(self) -> str:
        return self.mapping.ctl("quote_sent_sms_status")

    @property
    def entered_prop(self) -> str:
        return f"hs_v2_date_entered_{self.mapping.quote_sent_stage_id}"

    def _read_props(self) -> list[str]:
        return [*self.mapping.deal_read_properties(exclusion_rule_properties(self.settings)), self.entered_prop]

    # ------------------------------------------------------------------ sweep
    def sweep(self) -> int:
        """Queue every deal that entered Quote Sent recently and has no heads-up decision yet."""
        if not self.settings.quote_notice_enabled:
            return 0
        m, s = self.mapping, self.settings
        since = self.now() - timedelta(hours=s.quote_notice_max_age_hours)
        since_epoch = since.timestamp()
        cut = cutoff_epoch(s.go_live_cutoff) if s.go_live_cutoff else None
        if cut is not None:
            since_epoch = max(since_epoch, cut)
        deals = self.hs.search_deals(
            [{"filters": [{"propertyName": "pipeline", "operator": "EQ", "value": m.pipeline_id},
                          {"propertyName": "dealstage", "operator": "EQ", "value": m.quote_sent_stage_id},
                          {"propertyName": self.entered_prop, "operator": "GTE",
                           "value": str(int(since_epoch * 1000))},
                          {"propertyName": self.status_prop, "operator": "NOT_HAS_PROPERTY"}]}],
            self._read_props(), limit=500)
        n = 0
        for d in deals:
            if self.store.once(f"quote-notice-queued:{d['id']}"):
                self.store.enqueue("quote_notice", {"deal_id": d["id"]})
                n += 1
        return n

    # ------------------------------------------------------------------ release
    def release(self, deal_id: str) -> dict[str, Any]:
        with self.store.deal_lock(deal_id, self.settings.lock_ttl_seconds) as ok:
            if not ok:
                raise RuntimeError("deal locked; retry")
            return self._release(deal_id)

    def _eligible(self, props: dict[str, Any]) -> str:
        m, s = self.mapping, self.settings
        if str(props.get("pipeline")) != m.pipeline_id:
            return "not in New Business pipeline"
        if str(props.get("dealstage")) != m.quote_sent_stage_id:
            return "deal is no longer in Quote Sent"
        if props.get(self.status_prop):
            return "heads-up already decided for this deal"
        entered = cutoff_epoch(props.get(self.entered_prop))
        if entered is None:
            return "no Quote Sent entry time"
        if self.now().timestamp() - entered > s.quote_notice_max_age_hours * 3600:
            return "quote was sent too long ago"
        if s.go_live_cutoff:
            cut = cutoff_epoch(s.go_live_cutoff)
            created = cutoff_epoch(props.get("createdate"))
            if created is None or created < cut or entered < cut:
                return "deal created or quoted before go-live cutoff"
        owner = props.get("hubspot_owner_id")
        if owner and str(owner) in s.excluded_owner_ids:
            return "owner excluded"
        for rule in s.exclusion_property_rules:
            if _rule_matches(rule, props):
                return f"excluded by rule on {rule['property']}"
        return ""

    def _release(self, deal_id: str) -> dict[str, Any]:
        s = self.settings
        if not s.quote_notice_enabled:
            return {"released": False, "reason": "quote-sent heads-up disabled"}
        props = self.hs.get_deal(deal_id, self._read_props())["properties"]
        why = self._eligible(props)
        if why:
            return {"released": False, "reason": why}

        why = deal_role_block(self.mapping, props)
        if why:
            return self._not_eligible(deal_id, props, why)
        contact_id, why = select_insured_contact(s, self.hs.get_deal_contacts(deal_id))
        if not contact_id:
            return self._not_eligible(deal_id, props, why)
        consent = check_sms_consent(self.hs, self.store, s, self.mapping, contact_id)
        if not consent.ok:
            return self._not_eligible(deal_id, props, consent.reason)
        phone = consent.phone or ""

        zones = candidate_zones(props.get("purchasing_state"), props.get("purchasing_address"))
        now = self.now()
        kw = {"start_hour": s.send_window_start_hour, "end_hour": s.send_window_end_hour,
              "reminder_delay_hours": 0}  # one text, no reminder
        if s.send_window_enabled and not window_open(now, zones, **kw):
            at = next_open(now, zones, **kw)
            if at is None:
                return {"released": False, "reason": "no send window found", "zones": zones}
            if self.store.once(f"quote-notice-deferred:{deal_id}"):
                self.store.enqueue("quote_notice", {"deal_id": deal_id},
                                   delay=max(0.0, (at - now).total_seconds()))
            log.info("quote-sent heads-up for deal %s held until %s", deal_id, at.isoformat())
            return {"released": False, "reason": "outside send window", "scheduled_for": at.isoformat(),
                    "zones": zones}

        if not self.store.once(f"quote-notice-released:{deal_id}"):
            return {"released": False, "reason": "heads-up already released for this deal"}
        self.store.add_notice(deal_id=deal_id, contact_id=contact_id, phone=phone, kind=KIND)
        self.hs.update_deal(deal_id, {self.status_prop: "released"})
        self.store.audit(deal_id=deal_id, prop=self.status_prop, original=props.get(self.status_prop),
                         new="released", source="quote_notice", review_status="applied", mode=s.mode)
        log.info("released quote-sent heads-up for deal %s (phone %s)", deal_id, mask(phone))
        return {"released": True, "deal_id": deal_id, "contact_id": contact_id}

    def _not_eligible(self, deal_id: str, props: dict[str, Any], reason: str) -> dict[str, Any]:
        # Recorded on the deal so the sweep stops picking it up. No task: the quote was emailed anyway.
        self.hs.update_deal(deal_id, {self.status_prop: "not_eligible_for_sms"})
        self.store.audit(deal_id=deal_id, prop=self.status_prop, original=props.get(self.status_prop),
                         new="not_eligible_for_sms", evidence=reason, source="quote_notice",
                         review_status="applied", mode=self.settings.mode)
        return {"released": False, "reason": reason}
