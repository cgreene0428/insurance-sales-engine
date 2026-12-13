"""Call-in consent (owner rule, 2026-12-13).

A customer who calls us on 205-451-4294 (QR_CALL_IN_NUMBERS) and is answered
counts as consenting to the quote texts, unless they said no on the call. A "no"
is recorded by the agent tagging the call "No texts" (QR_NO_TEXT_TAG) in
Aircall; that is handled exactly like a STOP text: permanent block, consent set
to false and an opt-out note on the contact.

What is recorded:
  * the answered call (call id, number, time) in the service's own store; the
    consent check reads it at send time, so a contact created after the call
    is still covered
  * contact property call_in_sms_consent = yes / no, plus a note on the contact
  * sms_receiving_allowed (the website checkbox, which includes marketing) is
    never set to true from a call

Only calls at or after the go-live cutoff count. Missed calls and voicemails do not.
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


def call_in_note_body(phone: str, call_id: str, started: float, line: str) -> str:
    et = datetime.fromtimestamp(started, timezone.utc).astimezone(ZoneInfo("America/New_York"))
    pretty_line = f"{line[2:5]}-{line[5:8]}-{line[8:]}" if line.startswith("+1") and len(line) == 12 else line
    return ("<p><strong>SMS CONSENT FROM CALL-IN</strong></p>"
            f"<p>On {et.strftime('%b %d, %Y %I:%M %p ET')} the customer called our line {pretty_line} from the "
            f"number ending {phone[-4:]} and the call was answered.</p>"
            "<p>Under the agency's call-in rule this counts as consent to text them about their quote "
            "(missing information and quote-sent texts) from +1 866-694-1514. It is not marketing consent.</p>"
            "<p>If they said they do not want texts, tag the call \"No texts\" in Aircall and they will be "
            "removed from all SMS.</p>"
            f"<p>Aircall call id: {call_id}</p>")


def record_yes(hs: Any, store: Any, mapping: Mapping, phone: str, call_id: str, started: float, line: str) -> list[str]:
    """Write call_in_sms_consent=yes (+ one note) on every contact with this number that has no answer yet."""
    prop, consent = consent_prop(mapping), mapping.contact["consent"]
    done: list[str] = []
    for cid in hs.find_contacts_by_phone(phone):
        p = hs.get_contact(cid, [prop, consent]).get("properties", {})
        if p.get(prop) or p.get(consent) == "false":
            continue
        hs.update_contact(cid, {prop: "yes"})
        store.audit(deal_id=None, prop=f"contact:{cid}:{prop}", new="yes", source="call_in",
                    evidence=f"answered call {call_id}", review_status="applied", message_id=call_id)
        if store.once(f"call-in-note:{cid}"):
            hs.create_contact_note(cid, call_in_note_body(phone, call_id, started, line))
        done.append(cid)
    return done


def handle_call(hs: Any, store: Any, settings: Settings, mapping: Mapping, call: AircallCall) -> dict[str, Any]:
    if not settings.call_in_consent_enabled:
        return {"outcome": "ignored", "reason": "call-in consent disabled"}
    if call.direction != "inbound" or call.our_number not in settings.call_in_numbers or not call.external_number:
        return {"outcome": "ignored", "reason": "not an inbound call on a call-in line"}
    phone = call.external_number

    if any(t.strip().casefold() == settings.no_text_tag.casefold() for t in call.tags):
        apply_revocation(hs, store, mapping, phone, call.call_id, CALL_NO_REASON)
        prop = consent_prop(mapping)
        for cid in hs.find_contacts_by_phone(phone):
            hs.update_contact(cid, {prop: "no"})
            store.audit(deal_id=None, prop=f"contact:{cid}:{prop}", new="no", source="call_in",
                        evidence=f"call {call.call_id} tagged {settings.no_text_tag}", review_status="applied",
                        message_id=call.call_id)
        log.info("call %s from %s tagged no-texts: number blocked", call.call_id, mask(phone))
        return {"outcome": "said_no", "phone": mask(phone)}

    if not call.answered:
        return {"outcome": "ignored", "reason": "call was not answered"}
    started = cutoff_epoch(call.started_at) if not isinstance(call.started_at, (int, float)) else float(call.started_at)
    if started is None:
        return {"outcome": "ignored", "reason": "no call start time"}
    if settings.go_live_cutoff and started < (cutoff_epoch(settings.go_live_cutoff) or 0):
        return {"outcome": "ignored", "reason": "call before go-live cutoff"}
    if store.is_suppressed(phone):
        return {"outcome": "ignored", "reason": "number previously opted out"}
    store.record_call_in(call.call_id, phone, started)
    contacts = record_yes(hs, store, mapping, phone, call.call_id, started, call.our_number or "")
    log.info("answered call-in %s from %s recorded (%d contacts updated)", call.call_id, mask(phone), len(contacts))
    return {"outcome": "call_in_recorded", "contacts": contacts}
