"""SMS consent verification, STOP / revocation detection and suppression.

Unknown or missing consent always means NO SMS.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from typing import Any

from .config import Mapping, Settings, cutoff_epoch
from .phone import normalize_phone

STOP_KEYWORDS = {"stop", "stopall", "stop all", "unsubscribe", "cancel", "end", "quit", "revoke", "optout",
                 "opt out", "opt-out", "remove me"}
_REVOKE_PATTERNS = [
    r"\bstop\b.*\b(text|txt|messag|contact)",
    r"\b(don'?t|do not|never)\b.*\b(text|txt|message|contact)\b.*\bme\b",
    r"\bremove me\b", r"\btake me off\b", r"\bunsubscribe\b", r"\bopt(\s|-)?out\b",
    r"\bno more (texts|messages)\b", r"\bleave me alone\b",
]


def is_stop_keyword(body: str | None) -> bool:
    """Exact carrier-style keyword (whole message)."""
    if not body:
        return False
    t = re.sub(r"[^a-z\s-]", "", body.strip().lower()).strip()
    return t in STOP_KEYWORDS


def looks_like_revocation(body: str | None) -> bool:
    """Conservative natural-language revocation check (any match => suppress)."""
    if not body:
        return False
    if is_stop_keyword(body):
        return True
    t = body.lower()
    return any(re.search(p, t) for p in _REVOKE_PATTERNS)


@dataclass
class ConsentResult:
    ok: bool
    reason: str
    phone: str | None = None
    contact_id: str | None = None


def _ts(v: str | None) -> float | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def select_insured_contact(settings: Settings, deal_contacts: list[dict[str, Any]]) -> tuple[str | None, str]:
    if not deal_contacts:
        return None, "deal has no associated contact"
    if len(deal_contacts) == 1:
        return deal_contacts[0]["id"], ""
    if settings.insured_association_type_ids:
        hits = [c for c in deal_contacts if set(c["type_ids"]) & set(settings.insured_association_type_ids)]
        if len(hits) == 1:
            return hits[0]["id"], ""
    return None, "multiple contacts on deal and no single insured association label"


def _norm_label(s: Any) -> str:
    return " ".join(str(s or "").split()).casefold()


def _common_blocks(store: Any, settings: Settings, mapping: Mapping, phone: str, p: dict[str, Any]) -> str:
    cp = mapping.contact
    if p.get(cp["role"]) in mapping.non_insured_roles:
        return f"contact role '{p.get(cp['role'])}' is not the insured"
    if settings.go_live_cutoff:
        created = cutoff_epoch(p.get("createdate"))
        if created is None or created < cutoff_epoch(settings.go_live_cutoff):
            return "contact created before go-live cutoff"
    if store.is_suppressed(phone):
        return "phone is on the suppression list"
    for sig in cp["opt_out_signals"]:
        v = p.get(sig["property"])
        if sig["rule"] == "has_value" and v not in (None, ""):
            return f"opt-out recorded in {sig['property']}"
        if sig["rule"] == "equals" and v == sig["value"]:
            return f"opt-out recorded in {sig['property']}"
    return ""


def _call_in_consent(store: Any, settings: Settings, mapping: Mapping, contact_id: str, phone: str,
                     p: dict[str, Any], hist: dict[str, Any], no: Any) -> "ConsentResult":
    """Verbal consent asked for on a call: call_in_sms_consent = yes (set by an agent in HubSpot, or by
    the service from a "Texts OK" call tag). An answered call on its own is never consent."""
    if not settings.call_in_consent_enabled:
        return no("verbal call consent disabled", phone)
    prop = mapping.contact.get("call_in_consent", {}).get("name", "call_in_sms_consent")
    value = p.get(prop)
    if value == "no":
        return no("customer said no to texts on a call", phone)
    if value != "yes":
        tagged = store.latest_call_in(phone)
        if not tagged:
            return no("no verbal consent recorded from a call", phone)
        return ConsentResult(True, f"verbal consent, call tagged {settings.yes_text_tag} "
                                   f"(Aircall call {tagged['call_id']})", phone, contact_id)
    entries = hist.get(prop) or []
    if not entries:
        return no("verbal consent has no history", phone)
    latest = max(entries, key=lambda h: _ts(h.get("timestamp")) or 0)
    at = _ts(latest.get("timestamp"))
    if latest.get("value") != "yes" or at is None:
        return no("latest verbal consent entry is not yes", phone)
    if settings.go_live_cutoff and at < (cutoff_epoch(settings.go_live_cutoff) or 0):
        return no("verbal consent recorded before go-live cutoff", phone)
    # Consent belongs to the number it was given for: refuse if the phone changed afterwards.
    for h in hist.get(mapping.contact["recipient_phone"]) or []:
        t = _ts(h.get("timestamp"))
        if t is not None and t > at + settings.consent_phone_match_window_seconds:
            return no("recipient phone changed after verbal consent", phone)
    return ConsentResult(True, "verbal consent recorded on the contact", phone, contact_id)


def deal_role_block(mapping: Mapping, deal_props: dict[str, Any]) -> str:
    """The deal's "Are You A?" says the requester is not the insured (realtor, lender, agent): no text."""
    role = deal_props.get(mapping.deal_role_property)
    if role in mapping.non_insured_roles:
        return f"deal role '{role}' is not the insured"
    return ""


def check_sms_consent(hs: Any, store: Any, settings: Settings, mapping: Mapping, contact_id: str) -> ConsentResult:
    cp = mapping.contact
    consent_prop, phone_prop = cp["consent"], cp["recipient_phone"]
    opt_props = [s["property"] for s in cp["opt_out_signals"]]
    props = [consent_prop, phone_prop, cp["role"], "createdate", *cp.get("alternate_phones", []), *opt_props,
             cp.get("call_in_consent", {}).get("name", "call_in_sms_consent")]
    c = hs.get_contact(contact_id, props, history=[consent_prop, phone_prop,
                                                   cp.get("call_in_consent", {}).get("name", "call_in_sms_consent")])
    p = c.get("properties", {})
    hist = c.get("propertiesWithHistory", {}) or {}

    def no(reason: str, phone: str | None = None) -> ConsentResult:
        return ConsentResult(False, reason, phone, contact_id)

    phone = normalize_phone(p.get(phone_prop))
    if not phone:
        return no("no valid recipient phone")
    if p.get(consent_prop) == "false":  # form unchecked, STOP, or "No texts" on a call
        return no("sms_receiving_allowed is explicitly false", phone)
    blocked = _common_blocks(store, settings, mapping, phone, p)
    if blocked:
        return no(blocked, phone)
    form = _form_consent(settings, mapping, contact_id, phone, p, hist, no) \
        if p.get(consent_prop) == cp["consent_true_value"] else no("no website SMS consent", phone)
    if form.ok:
        return form
    # Owner rule 2026-12-13: consent the agent asked for and recorded on a call also counts for the
    # quote texts. Used only when the website consent does not verify.
    call = _call_in_consent(store, settings, mapping, contact_id, phone, p, hist, no)
    if not call.ok:
        return no(f"{form.reason}; {call.reason}", phone)
    prop = cp.get("call_in_consent", {}).get("name", "call_in_sms_consent")
    if not p.get(prop):  # contact was created after the tagged call: record it on the contact now
        from .call_in import record_yes
        rec = store.latest_call_in(phone)
        record_yes(hs, store, settings, mapping, phone, rec["call_id"], rec["started_at"])
    return call


def _form_consent(settings: Settings, mapping: Mapping, contact_id: str, phone: str, p: dict[str, Any],
                  hist: dict[str, Any], no: Any) -> ConsentResult:
    cp = mapping.contact
    consent_prop, phone_prop = cp["consent"], cp["recipient_phone"]
    # Evidence: the latest consent value must come from an approved form submission...
    consent_hist = hist.get(consent_prop) or []
    if not consent_hist:
        return no("no consent history available", phone)
    latest = max(consent_hist, key=lambda h: _ts(h.get("timestamp")) or 0)
    if latest.get("value") != cp["consent_true_value"]:
        return no("latest consent history entry is not affirmative", phone)
    if latest.get("sourceType") != "FORM":
        return no("consent not captured by a form submission", phone)
    # HubSpot records the consent checkbox's label as sourceLabel. sourceId is per
    # submission, so the approved wording (or an explicitly approved sourceId) is the key.
    labels = {_norm_label(x) for x in cp.get("approved_consent_labels", [])}
    ids = set(settings.approved_consent_form_ids)
    if not labels and not ids:
        return no("no approved consent wording or form configured", phone)
    if _norm_label(latest.get("sourceLabel")) not in labels and str(latest.get("sourceId")) not in ids:
        return no("consent captured by a form that is not approved", phone)
    consent_ts = _ts(latest.get("timestamp"))

    # ...and a phone captured by a form submission around the same time must be the
    # recipient phone, and must still be the current value.
    phone_hist = hist.get(phone_prop) or []
    same_submission = [h for h in phone_hist if h.get("sourceType") == "FORM"
                       and consent_ts is not None and _ts(h.get("timestamp")) is not None
                       and abs(_ts(h["timestamp"]) - consent_ts) <= settings.consent_phone_match_window_seconds]
    if not same_submission:
        return no("no phone captured on the consent form submission", phone)
    if not any(normalize_phone(h.get("value")) == phone for h in same_submission):
        return no("consented phone does not match the recipient phone", phone)
    if phone_hist:
        newest_phone = max(phone_hist, key=lambda h: _ts(h.get("timestamp")) or 0)
        if normalize_phone(newest_phone.get("value")) != phone:
            return no("recipient phone changed after consent", phone)
    return ConsentResult(True, "verified form consent", phone, contact_id)


CALL_NO_REASON = "said no on call"


def optout_note_body(phone: str, message_id: str | None, reason: str, now: datetime | None = None) -> str:
    """Contact-record note for an SMS opt-out. No message text, only the last 4 digits."""
    now = now or datetime.now(timezone.utc)
    et = now.astimezone(ZoneInfo("America/New_York")).strftime("%b %d, %Y %I:%M %p ET")
    last4 = (phone or "")[-4:] or "????"
    if reason == CALL_NO_REASON:
        said = (f"<p>On {et} a call from the number ending {last4} was tagged \"No texts\" in Aircall: "
                "the customer said on the phone that they do not want text messages.</p>")
        ref = "Aircall call id"
    else:
        how = "replied STOP (or another opt-out keyword)" if reason == "customer revoked" else "asked not to be texted"
        said = (f"<p>On {et} the customer {how} by text from the number ending {last4} "
                "to our line +1 866-694-1514.</p>")
        ref = "Aircall message id"
    lines = [
        "<p><strong>SMS OPT-OUT</strong></p>",
        said,
        "<p>They have been removed from all future SMS campaigns: SMS consent "
        "(sms_receiving_allowed) was set to false and the number is permanently blocked "
        "in the quote recovery service.</p>",
        "<p>Do not text this contact again unless they give new written consent.</p>",
    ]
    if message_id:
        lines.append(f"<p>{ref}: {message_id}</p>")
    return "".join(lines)


def apply_revocation(hs: Any, store: Any, mapping: Mapping, phone: str, message_id: str | None,
                     reason: str) -> list[dict[str, Any]]:
    """Suppress the number everywhere we control, regardless of earlier consent.
    Returns the correlations that were closed so callers can update their deals."""
    store.suppress(phone, reason, message_id)
    closed = store.close_correlations_for_phone(phone, "suppressed")
    consent_prop = mapping.contact["consent"]
    contact_ids = set(hs.find_contacts_by_phone(phone)) | {c["contact_id"] for c in closed}
    for cid in sorted(contact_ids):
        hs.update_contact(cid, {consent_prop: "false"})
        store.audit(deal_id=None, prop=f"contact:{cid}:{consent_prop}", new="false", source="sms_revocation",
                    review_status="applied", message_id=message_id)
        # Document the opt-out on the contact record itself (one note per contact and number).
        if store.once(f"optout-note:{cid}:{phone}"):
            hs.create_contact_note(cid, optout_note_body(phone, message_id, reason))
    status_prop = mapping.ctl("sms_info_request_status")
    deals = {c["deal_id"] for c in closed}
    for cid in contact_ids:
        for did in hs.get_contact_deals(cid):
            # Only deals this automation has touched; never re-stamp unrelated history.
            st = hs.get_deal(did, [status_prop])["properties"].get(status_prop)
            if st and st != "suppressed":
                deals.add(did)
    for did in sorted(deals):
        before = hs.get_deal(did, [status_prop])["properties"].get(status_prop)
        hs.update_deal(did, {status_prop: "suppressed"})
        store.audit(deal_id=did, prop=status_prop, original=before, new="suppressed", source="sms_revocation",
                    review_status="applied", message_id=message_id)
    return closed
