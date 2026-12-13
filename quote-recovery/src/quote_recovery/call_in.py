"""Verbal SMS consent on calls (owner rule, 2026-12-13).

An answered call is NOT consent. The agent asks for consent on the call and
records the answer in one of two ways:
  * tags the call in Aircall: "Texts OK" (QR_YES_TEXT_TAG) or "No texts"
    (QR_NO_TEXT_TAG), or
  * sets the contact's call_in_sms_consent to yes / no in HubSpot.

"Texts OK" on an inbound or outbound call on an Aircall line records the call
(id, number, time) in the service's store and sets call_in_sms_consent = yes
with a note on every contact with that number. "No texts" is handled exactly
like a STOP text: permanent block, sms_receiving_allowed = false,
call_in_sms_consent = no and an opt-out note. If both tags are on a call, the
no wins.

sms_receiving_allowed (the website checkbox, which includes marketing) is never
set to true from a call. Only consent given at or after the go-live cutoff counts.
Transcripts are not read: the account's Aircall plan does not include them.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from .aircall import AircallCall
from .config import Mapping, Settings, cutoff_epoch
from .consent import CALL_NO_REASON, apply_revocation
from .logging_utils import get_logger
from .phone import mask

log = get_logger(__name__)


def consent_prop(mapping: Mapping) -> str:
    return mapping.contact.get("call_in_consent", {}).get("name", "call_in_sms_consent")


def verbal_yes_note_body(phone: str, call_id: str, at: float, tag: str, evidence: str | None = None) -> str:
    et = datetime.fromtimestamp(at, timezone.utc).astimezone(ZoneInfo("America/New_York"))
    who = (f"The AI consent review read the call transcript and tagged the call \"{tag}\" in Aircall. "
           f"{evidence} Listen to the recording at that point to confirm; if it is wrong, change the tag."
           if evidence else f"The agent tagged the call \"{tag}\" in Aircall.")
    return ("<p><strong>SMS CONSENT GIVEN ON A CALL</strong></p>"
            f"<p>On {et.strftime('%b %d, %Y %I:%M %p ET')} the customer agreed on a phone call, from the number "
            f"ending {phone[-4:]}, to receive texts about their quote. {who}</p>"
            "<p>This covers texts about their quote (missing information and quote-sent texts) from "
            "+1 866-694-1514. It is not marketing consent. A STOP text or a \"No texts\" tag removes them "
            "from all SMS.</p>"
            f"<p>Aircall call id: {call_id}</p>")


def record_yes(hs: Any, store: Any, settings: Settings, mapping: Mapping, phone: str, call_id: str,
               at: float, evidence: str | None = None) -> list[str]:
    """Write call_in_sms_consent=yes (+ one note) on every contact with this number that has no answer yet."""
    prop, consent = consent_prop(mapping), mapping.contact["consent"]
    done: list[str] = []
    for cid in hs.find_contacts_by_phone(phone):
        p = hs.get_contact(cid, [prop, consent]).get("properties", {})
        if p.get(prop) or p.get(consent) == "false":
            continue
        hs.update_contact(cid, {prop: "yes"})
        store.audit(deal_id=None, prop=f"contact:{cid}:{prop}", new="yes", source="call_tag",
                    evidence=f"call {call_id} tagged {settings.yes_text_tag}", review_status="applied",
                    message_id=call_id)
        if store.once(f"verbal-yes-note:{cid}:{call_id}"):
            hs.create_contact_note(cid, verbal_yes_note_body(phone, call_id, at, settings.yes_text_tag, evidence))
        done.append(cid)
    return done


def handle_call(hs: Any, store: Any, settings: Settings, mapping: Mapping, call: AircallCall,
                evidence: str | None = None) -> dict[str, Any]:
    if not settings.call_in_consent_enabled:
        return {"outcome": "ignored", "reason": "call consent tags disabled"}
    if not call.external_number:
        return {"outcome": "ignored", "reason": "no customer number on the call"}
    phone = call.external_number
    tags = {t.strip().casefold() for t in call.tags}

    if settings.no_text_tag.casefold() in tags:
        apply_revocation(hs, store, mapping, phone, call.call_id, CALL_NO_REASON)
        prop = consent_prop(mapping)
        for cid in hs.find_contacts_by_phone(phone):
            hs.update_contact(cid, {prop: "no"})
            store.audit(deal_id=None, prop=f"contact:{cid}:{prop}", new="no", source="call_tag",
                        evidence=f"call {call.call_id} tagged {settings.no_text_tag}", review_status="applied",
                        message_id=call.call_id)
        if evidence:
            for cid in hs.find_contacts_by_phone(phone):
                if store.once(f"refusal-evidence:{cid}:{call.call_id}"):
                    hs.create_contact_note(cid, "<p><strong>SMS REFUSAL FOUND IN CALL RECORDING</strong></p>"
                                                f"<p>The AI consent review tagged Aircall call {call.call_id} "
                                                f"\"{settings.no_text_tag}\". {evidence}</p>")
        log.info("call %s from %s tagged no-texts: number blocked", call.call_id, mask(phone))
        return {"outcome": "said_no", "phone": mask(phone)}

    if settings.yes_text_tag.casefold() not in tags:
        return {"outcome": "ignored", "reason": "no consent tag on the call"}  # an answered call is not consent
    at = float(call.started_at) if isinstance(call.started_at, (int, float)) else cutoff_epoch(call.started_at)
    if at is None:
        return {"outcome": "ignored", "reason": "no call start time"}
    if settings.go_live_cutoff and at < (cutoff_epoch(settings.go_live_cutoff) or 0):
        return {"outcome": "ignored", "reason": "call before go-live cutoff"}
    if store.is_suppressed(phone):
        # They opted out before. A new yes on the phone is real consent, but the block is lifted by hand.
        store.add_exception("verbal_yes_after_opt_out", message_id=call.call_id,
                            detail="call tagged Texts OK for a number that opted out earlier; lift the block by hand")
        return {"outcome": "exception", "reason": "number previously opted out"}
    store.record_call_in(call.call_id, phone, at)
    contacts = record_yes(hs, store, settings, mapping, phone, call.call_id, at, evidence)
    log.info("verbal consent on call %s from %s recorded (%d contacts)", call.call_id, mask(phone), len(contacts))
    return {"outcome": "verbal_consent_recorded", "contacts": contacts}
