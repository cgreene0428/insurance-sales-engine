"""Part 4: release a deal to the HubSpot SMS workflow (FIG | Aircall SMS |
Missing Quote Information, id 1949835438).

This service never sends SMS itself. It sets two deal properties that the
workflow enrolls on, and only after every gate below passes:

  * research run finished and committed (run_id is 'completed')
  * deal still eligible; requested fields still missing in the CRM right now
  * exactly one insured contact; verified form consent for the recipient phone;
    no opt-out / suppression
  * no open request with the same fields (duplicate) and no request inside the
    cool-down window
  * send window: 8am-8pm Eastern and 8am-8pm in every zone the customer may be
    in, now and at the 2-day reminder; otherwise the release is scheduled for
    the next open moment (send_window.py)

The release write is the LAST write: {sms_info_request_id: <run_id>,
sms_info_request_status: "released"}. The workflow must enroll on
"sms_info_request_status is released" and re-enroll when sms_info_request_id
changes; it should re-check that status before every reminder.
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from typing import Any, Callable

from .config import Mapping, Settings
from .consent import check_sms_consent, deal_role_block, select_insured_contact
from .eligibility import deal_eligible, exclusion_rule_properties
from .logging_utils import get_logger
from .phone import mask
from .requirements import customer_summary, missing_fields, render_sms_preview
from .routing import review_task
from .send_window import candidate_zones, next_open, window_open

log = get_logger(__name__)


def fingerprint(deal_id: str, contact_id: str, phone: str, fields: list[str]) -> str:
    raw = json.dumps([deal_id, contact_id, phone, sorted(fields)])
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


class Outbound:
    def __init__(self, hs: Any, store: Any, settings: Settings, mapping: Mapping):
        self.hs, self.store, self.settings, self.mapping = hs, store, settings, mapping
        self.now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)

    def _window_kw(self) -> dict[str, Any]:
        s = self.settings
        return {"start_hour": s.send_window_start_hour, "end_hour": s.send_window_end_hour,
                "reminder_delay_hours": s.reminder_delay_hours}

    def release_deferred(self, deal_id: str, run_id: str, customer_fields: list[str]) -> dict[str, Any]:
        """Run a release that was held for the send window. Only the newest research run may release."""
        latest = self.store.latest_research_run(deal_id)
        if not latest or latest["run_id"] != run_id:
            return {"released": False, "reason": "superseded by a newer research run"}
        with self.store.deal_lock(deal_id, self.settings.lock_ttl_seconds) as ok:
            if not ok:
                raise RuntimeError("deal locked; retry")
            return self.release(deal_id, run_id, customer_fields, {})

    def release(self, deal_id: str, run_id: str, customer_fields: list[str],
                props: dict[str, Any]) -> dict[str, Any]:
        m, s = self.mapping, self.settings
        status_prop, id_prop = m.ctl("sms_info_request_status"), m.ctl("sms_info_request_id")

        run = self.store.research_run(run_id)
        if not run or run["status"] != "completed" or run["deal_id"] != deal_id:
            return {"released": False, "reason": "research run not completed"}

        # Re-read: release only what is still missing *now*.
        props = self.hs.get_deal(deal_id, m.deal_read_properties(exclusion_rule_properties(s)))["properties"]
        elig = deal_eligible(m, s, props)
        if not elig.ok:
            return {"released": False, "reason": elig.reason}
        still = set(missing_fields(m, props))
        fields = [f for f in customer_fields if f in still]
        if not fields:
            return {"released": False, "reason": "requested fields no longer missing"}
        if props.get(status_prop) == "suppressed":
            return {"released": False, "reason": "deal SMS suppressed"}

        why = deal_role_block(m, props)
        if why:
            return self._not_eligible(deal_id, props, why, fields)
        contact_id, why = select_insured_contact(s, self.hs.get_deal_contacts(deal_id))
        if not contact_id:
            return self._not_eligible(deal_id, props, why, fields)
        consent = check_sms_consent(self.hs, self.store, s, m, contact_id)
        if not consent.ok:
            return self._not_eligible(deal_id, props, consent.reason, fields)
        phone = consent.phone or ""

        fp = fingerprint(deal_id, contact_id, phone, fields)
        now = time.time()
        for c in self.store.correlations_for_deal(deal_id):
            if c["request_fingerprint"] == fp and c["status"] in ("open", "replied"):
                return {"released": False, "reason": "duplicate: same request already open"}
            if c["status"] in ("open", "replied", "stage_changed") and \
                    now - c["released_at"] < s.request_cooldown_hours * 3600:
                return {"released": False, "reason": "cool-down: another request is still open"}
        if props.get(status_prop) == "reply_received":
            return {"released": False, "reason": "customer replied; waiting on sales review"}

        upd: dict[str, Any] = {id_prop: run_id, status_prop: "released"}
        if s.move_to_need_info_stage_on_release and str(props.get("dealstage")) == m.quoting_queue_stage_id:
            upd["dealstage"] = "231993213"
        release_stage = str(upd.get("dealstage", props.get("dealstage")))
        zones = candidate_zones(props.get("purchasing_state"), props.get("purchasing_address"))
        now = self.now()
        if s.send_window_enabled and not window_open(now, zones, **self._window_kw()):
            at = next_open(now, zones, **self._window_kw())
            if at is None:
                return {"released": False, "reason": "no send window found", "zones": zones}
            if self.store.once(f"deferred-release:{run_id}"):
                self.store.enqueue("release", {"deal_id": deal_id, "run_id": run_id, "fields": fields},
                                   delay=max(0.0, (at - now).total_seconds()))
            log.info("deal %s held for send window until %s (zones %s)", deal_id, at.isoformat(), zones)
            return {"released": False, "reason": "outside send window", "scheduled_for": at.isoformat(),
                    "zones": zones}

        corr_id = self.store.create_correlation(deal_id=deal_id, contact_id=contact_id, phone=phone,
                                                requested_fields=fields, fingerprint=fp, run_id=run_id,
                                                release_stage=release_stage)
        summary = customer_summary(m, fields)
        self.store.add_message(correlation_id=corr_id, provider_message_id=None, direction="outbound_pending",
                               phone=phone, body=render_sms_preview(summary))
        self.hs.update_deal(deal_id, upd)  # LAST write: this is what releases the workflow
        for k, v in upd.items():
            self.store.audit(deal_id=deal_id, prop=k, original=props.get(k), new=v, source="release",
                             review_status="applied", run_id=run_id, mode=s.mode)
        log.info("released deal %s to SMS workflow (corr %s, phone %s, fields %s)",
                 deal_id, corr_id, mask(phone), fields)
        return {"released": True, "correlation_id": corr_id, "fields": fields, "summary": summary,
                "sms_preview": render_sms_preview(summary)}

    def _not_eligible(self, deal_id: str, props: dict[str, Any], reason: str, fields: list[str]) -> dict[str, Any]:
        status_prop = self.mapping.ctl("sms_info_request_status")
        if props.get(status_prop) != "not_eligible_for_sms":
            self.hs.update_deal(deal_id, {status_prop: "not_eligible_for_sms"})
            self.store.audit(deal_id=deal_id, prop=status_prop, original=props.get(status_prop),
                             new="not_eligible_for_sms", evidence=reason, source="release",
                             review_status="applied", mode=self.settings.mode)
        if self.store.once(f"no-sms-task:{deal_id}:{sorted(fields)}"):
            review_task(self.hs, self.settings, deal_id, props, "Quote recovery: call customer for missing info",
                        "Automated SMS not allowed: " + reason + ".\nStill needed: "
                        + customer_summary(self.mapping, fields) + ".")
        return {"released": False, "reason": reason}

    def record_outbound_sent(self, phone: str, provider_message_id: str, body: str) -> str | None:
        """message.sent from our number: attach the Aircall id to the open correlation."""
        cid = self.store.attach_outbound_message(phone, provider_message_id)
        if cid:
            self.store.add_message(correlation_id=cid, provider_message_id=provider_message_id,
                                   direction="outbound", phone=phone, body=body)
        return cid
