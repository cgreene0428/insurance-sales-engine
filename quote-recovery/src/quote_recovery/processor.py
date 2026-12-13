"""Parts 5-8: process one Aircall message event end to end.

Never matches a deal on phone number alone when more than one active deal
could belong to the sender. When the deal cannot be identified, an exception
is recorded and NO deal property is changed.
"""
from __future__ import annotations

from typing import Any

from .aircall import INBOUND_EVENTS, OUTBOUND_EVENTS, AircallMessage
from .config import Mapping, Settings
from .consent import apply_revocation, looks_like_revocation
from .eligibility import deal_eligible, exclusion_rule_properties
from .extraction import ExtractionInput, Extractor
from .hubspot import PermanentError, RetryableError
from .logging_utils import get_logger
from .outbound import Outbound
from .phone import phone_hash
from .requirements import missing_fields
from .routing import missing_updates, only_changes, review_task, route_complete
from .validation import validate_extraction

log = get_logger(__name__)


class InboundProcessor:
    def __init__(self, hs: Any, store: Any, settings: Settings, mapping: Mapping, extractor: Extractor):
        self.hs, self.store, self.settings, self.mapping, self.extractor = hs, store, settings, mapping, extractor
        self.outbound = Outbound(hs, store, settings, mapping)

    # ------------------------------------------------------------------ helpers
    def _props(self) -> list[str]:
        return self.mapping.deal_read_properties(exclusion_rule_properties(self.settings))

    def _exception(self, kind: str, msg: AircallMessage, deal_id: str | None = None, detail: str = "") -> dict:
        eid = self.store.add_exception(kind, deal_id=deal_id, phone_hash=phone_hash(msg.external_number),
                                       message_id=msg.message_id, detail=detail)
        log.info("exception %s (%s) message %s deal %s", kind, eid, msg.message_id, deal_id)
        return {"outcome": "exception", "kind": kind, "exception_id": eid, "deal_id": deal_id}

    def _set_status(self, deal_id: str, props: dict[str, Any], status: str, msg_id: str) -> None:
        sp = self.mapping.ctl("sms_info_request_status")
        if props.get(sp) == status:
            return
        self.hs.update_deal(deal_id, {sp: status})
        self.store.audit(deal_id=deal_id, prop=sp, original=props.get(sp), new=status, source="sms_reply",
                         review_status="applied", message_id=msg_id, mode=self.settings.mode)
        props[sp] = status

    # ------------------------------------------------------------------ entry
    def handle(self, msg: AircallMessage) -> dict[str, Any]:
        s = self.settings
        if msg.event in OUTBOUND_EVENTS:
            if msg.our_number == s.approved_sms_number and msg.external_number:
                cid = self.outbound.record_outbound_sent(msg.external_number, msg.message_id, msg.body)
                return {"outcome": "outbound_recorded", "correlation_id": cid}
            return {"outcome": "ignored", "reason": "outbound from non-approved number"}
        if msg.event not in INBOUND_EVENTS:
            return {"outcome": "ignored", "reason": f"event {msg.event}"}
        if msg.direction != "inbound":
            return {"outcome": "ignored", "reason": "not inbound"}
        if msg.our_number in s.excluded_sms_numbers:
            return self._exception("excluded_number", msg, detail="received on excluded (205) number; not processed")
        if msg.our_number != s.approved_sms_number:
            return self._exception("unapproved_number", msg, detail="received on a number other than 866-694-1514")
        if not msg.external_number:
            return self._exception("no_sender_number", msg)

        phone = msg.external_number
        # STOP / revocation is applied before anything else and regardless of matching.
        if looks_like_revocation(msg.body):
            closed = apply_revocation(self.hs, self.store, self.mapping, phone, msg.message_id, "customer revoked")
            for c in closed:
                self.store.add_message(correlation_id=c["id"], provider_message_id=msg.message_id,
                                       direction="inbound", phone=phone, body=msg.body)
            return {"outcome": "suppressed", "deals": sorted({c["deal_id"] for c in closed})}
        if self.store.is_suppressed(phone):
            return self._exception("message_from_suppressed_number", msg,
                                   detail="sender previously opted out; no automation applied")

        match = self._match(msg)
        if "deal_id" not in match or match.get("outcome") == "exception":
            return match
        if "notice" in match:
            return self._notice_reply(msg, match["deal_id"])
        corr, deal_id = match["correlation"], match["deal_id"]
        self.store.add_message(correlation_id=corr["id"], provider_message_id=msg.message_id,
                               direction="inbound", phone=phone, body=msg.body)
        with self.store.deal_lock(deal_id, s.lock_ttl_seconds) as ok:
            if not ok:
                raise RetryableError(f"deal {deal_id} is locked by another worker")
            return self._process_for_deal(msg, corr, deal_id)

    # ------------------------------------------------------------------ matching
    def _match(self, msg: AircallMessage) -> dict[str, Any]:
        m, s = self.mapping, self.settings
        phone = msg.external_number or ""
        corrs = self.store.open_correlations_for_phone(phone, s.correlation_window_days)
        notices = self.store.recent_notices_for_phone(phone, s.notice_reply_window_days)
        if not corrs:
            if notices:
                return self._match_notice(msg, notices)
            return self._exception("unmatched_sender", msg, detail="no open information request for this number")
        if len({c["deal_id"] for c in corrs} | {n["deal_id"] for n in notices}) > 1:
            return self._exception("ambiguous_sender", msg, detail="open requests on more than one deal")
        corr = corrs[0]
        deal = self.hs.get_deal(corr["deal_id"], self._props())
        elig = deal_eligible(m, s, deal["properties"])
        if not elig.ok:
            return self._exception("reply_after_ineligible", msg, deal_id=corr["deal_id"],
                                   detail=f"deal no longer eligible ({elig.reason}); no changes made")
        # Any OTHER active, eligible deal reachable from this phone makes the match unsafe.
        others: set[str] = set()
        for cid in self.hs.find_contacts_by_phone(phone):
            for did in self.hs.get_contact_deals(cid):
                if did == corr["deal_id"]:
                    continue
                d = self.hs.get_deal(did, self._props())
                if deal_eligible(m, s, d["properties"]).ok:
                    others.add(did)
        if others:
            return self._exception("multiple_active_deals", msg, deal_id=corr["deal_id"],
                                   detail=f"sender has {len(others) + 1} active deals; needs manual matching")
        return {"correlation": corr, "deal_id": corr["deal_id"]}

    def _match_notice(self, msg: AircallMessage, notices: list[dict[str, Any]]) -> dict[str, Any]:
        """A reply to the quote-sent heads-up. Only a task is created, so the checks are lighter,
        but the deal must still be unambiguous."""
        m, s = self.mapping, self.settings
        deals = {n["deal_id"] for n in notices}
        if len(deals) > 1:
            return self._exception("ambiguous_sender", msg, detail="quote-sent texts on more than one deal")
        deal_id = next(iter(deals))
        phone = msg.external_number or ""
        for cid in self.hs.find_contacts_by_phone(phone):
            for did in self.hs.get_contact_deals(cid):
                if did != deal_id and deal_eligible(m, s, self.hs.get_deal(did, self._props())["properties"]).ok:
                    return self._exception("multiple_active_deals", msg, deal_id=deal_id,
                                           detail="sender also has a deal waiting on information; needs manual matching")
        return {"notice": notices[0], "deal_id": deal_id}

    def _notice_reply(self, msg: AircallMessage, deal_id: str) -> dict[str, Any]:
        """No AI, no deal edits, no automated answer: the deal owner replies in Aircall."""
        props = self.hs.get_deal(deal_id, self._props())["properties"]
        if self.store.once(f"notice-reply-task:{msg.message_id}"):
            review_task(self.hs, self.settings, deal_id, props,
                        "Customer replied to the quote-sent text - reply to them",
                        f"The customer texted back after the quote-sent heads-up (Aircall message {msg.message_id}). "
                        "Read and answer it in Aircall. Nothing on the deal was changed.\n"
                        "Do not promise coverage or eligibility in a reply without licensed review.")
        return {"outcome": "notice_reply", "deal_id": deal_id}

    # ------------------------------------------------------------------ main work
    def _process_for_deal(self, msg: AircallMessage, corr: dict[str, Any], deal_id: str) -> dict[str, Any]:
        m, s = self.mapping, self.settings
        props = self.hs.get_deal(deal_id, self._props())["properties"]
        # Pause further automated reminders first.
        self._set_status(deal_id, props, "reply_received", msg.message_id)
        self.store.set_correlation_status(corr["id"], "replied")
        snapshot = dict(props)

        unresolved = missing_fields(m, snapshot)
        allowed = m.writable_from_sms()
        convo = self.store.conversation(corr["id"])
        history = [{"from": "customer" if c["direction"] == "inbound" else "agency", "text": c["body"] or ""}
                   for c in convo if c["provider_message_id"] != msg.message_id]
        customer_texts = [c["body"] or "" for c in convo if c["direction"] == "inbound"]
        inp = ExtractionInput(
            latest_message=msg.body, history=history, requested_fields=corr["requested_fields"],
            unresolved_fields=unresolved, allowed_fields=allowed,
            allowed_values={f: m.fields[f].get("allowed_values", []) for f in allowed})
        extraction = self.extractor.extract(inp)
        intent = extraction["intent"]

        if intent == "revoke_consent":
            apply_revocation(self.hs, self.store, m, msg.external_number or "", msg.message_id, "AI-detected revocation")
            return {"outcome": "suppressed", "deals": [deal_id]}
        if intent == "wrong_person":
            self._set_status(deal_id, props, "human_review", msg.message_id)
            review_task(self.hs, s, deal_id, props, "Quote recovery: customer says wrong person/property",
                        f"SMS reply (message {msg.message_id}) says this is the wrong person or property. "
                        "No fields were changed.")
            return self._exception("wrong_person", msg, deal_id=deal_id)

        decisions = validate_extraction(m, extraction, snapshot, customer_texts, allowed)
        accepted = [d for d in decisions if d.status == "accept"]
        writes: dict[str, Any] = {}
        for d in accepted:
            writes.update(d.writes)

        # Re-read immediately before writing; abort on any intervening edit.
        current = self.hs.get_deal(deal_id, self._props())["properties"]
        watched = set(writes) | {m.ctl(k) for k in ("missing_information", "missing_information_summary",
                                                     "missing_info_owner", "blocked_reason")} | {
                   m.fields[f]["hubspot_property"] for f in allowed} | {"dealstage"}
        changed = sorted(p for p in watched if (current.get(p) or "") != (snapshot.get(p) or ""))
        if changed:
            self._set_status(deal_id, current, "human_review", msg.message_id)
            review_task(self.hs, s, deal_id, current, "Quote recovery: deal changed while processing a reply",
                        f"Properties changed by someone else during processing: {', '.join(changed)}. "
                        f"Reply {msg.message_id} was NOT applied. Please review manually.")
            return self._exception("concurrent_update", msg, deal_id=deal_id, detail=",".join(changed))
        if not deal_eligible(m, s, current).ok:
            return self._exception("reply_after_ineligible", msg, deal_id=deal_id, detail="became ineligible")

        if writes:
            self.hs.update_deal(deal_id, writes)
            for d in accepted:
                for prop, val in d.writes.items():
                    self.store.audit(deal_id=deal_id, prop=prop, original=snapshot.get(prop), new=val,
                                     evidence=d.evidence, source="sms_reply", review_status="applied",
                                     message_id=msg.message_id, mode=s.mode)
        for d in decisions:
            if d.status in ("conflict", "reject"):
                self.store.audit(deal_id=deal_id, prop=m.fields.get(d.field, {}).get("hubspot_property", d.field),
                                 original=d.current, new=d.value, evidence=d.evidence, source="sms_reply",
                                 review_status=f"needs_review:{d.status}:{d.reason}", message_id=msg.message_id,
                                 mode=s.mode)

        unknown = [f for f in extraction.get("unknown_fields", []) if f in m.fields]
        if unknown:
            self.store.mark_customer_unknown(deal_id, unknown)

        # Recalculate from the CRM, not from the extraction.
        after = self.hs.get_deal(deal_id, self._props())["properties"]
        missing = missing_fields(m, after)
        conflicts = [d for d in decisions if d.status == "conflict"]
        rejects = [d for d in decisions if d.status == "reject"]
        questions = extraction.get("customer_questions", [])
        needs_review = bool(extraction.get("requires_human_review") or conflicts or rejects or questions
                            or intent in ("question", "other"))

        result: dict[str, Any] = {"outcome": "processed", "deal_id": deal_id, "intent": intent,
                                  "written": writes, "missing": missing,
                                  "decisions": [(d.field, d.status, d.reason) for d in decisions]}
        if not missing and not conflicts:
            route_complete(self.hs, self.store, s, m, deal_id, after, source="sms_reply", message_id=msg.message_id)
            result["routed"] = "quoting_queue"
            # No automated replies (owner, 2026-12-13): an agent answers every reply in Aircall.
            subject = ("Quote recovery: customer asked a question" if questions else
                       "Quote recovery: customer sent everything - reply to thank them")
            review_task(self.hs, s, deal_id, after, subject, _task_body(msg, questions, conflicts, rejects, unknown))
            return result

        all_unknown = set(self.store.customer_unknown(deal_id))
        customer_fields = [f for f in missing if m.requestable(f) and f not in all_unknown]
        upd = missing_updates(m, missing, customer_fields)
        upd[m.ctl("sms_info_request_status")] = "human_review" if needs_review else "reply_received"
        upd = only_changes(after, upd)
        if upd:
            self.hs.update_deal(deal_id, upd)
        for k, v in upd.items():
            self.store.audit(deal_id=deal_id, prop=k, original=after.get(k), new=v, source="sms_reply",
                             review_status="applied", message_id=msg.message_id, mode=s.mode)
        if unknown:
            subject = "Quote recovery: customer doesn't know - research needed"
        elif conflicts:
            subject = "Quote recovery: customer reply conflicts with deal data"
        elif questions:
            subject = "Quote recovery: customer asked a question"
        elif needs_review:
            subject = "Quote recovery: reply needs review"
        else:
            subject = "Quote recovery: partial reply - review follow-up"
        review_task(self.hs, s, deal_id, after, subject, _task_body(msg, questions, conflicts, rejects, unknown,
                                                                     still=customer_fields or missing))
        result["routed"] = "sales_review"
        return result


def _task_body(msg: AircallMessage, questions: list[str], conflicts: list, rejects: list, unknown: list[str],
               still: list[str] | None = None) -> str:
    lines = [f"Customer SMS reply (Aircall message {msg.message_id}). Automation has paused reminders.",
             "Do not promise coverage or eligibility in a reply without licensed review."]
    if questions:
        lines.append("Customer questions (unanswered): " + " | ".join(questions))
    for d in conflicts:
        lines.append(f"CONFLICT {d.field}: CRM '{d.current}' vs customer '{d.value}' ({d.reason}). Not overwritten.")
    for d in rejects:
        lines.append(f"NOT APPLIED {d.field}: {d.reason}.")
    if unknown:
        lines.append("Customer does not know: " + ", ".join(unknown) + " (will not be asked again by automation).")
    if still:
        lines.append("Still missing: " + ", ".join(still))
    return "\n".join(lines)


def handle_safely(proc: InboundProcessor, msg: AircallMessage) -> dict[str, Any]:
    """Wrapper used by the worker: permanent errors become exceptions, retryable ones propagate."""
    try:
        return proc.handle(msg)
    except RetryableError:
        raise
    except PermanentError as e:
        return proc._exception("permanent_error", msg, detail=str(e)[:300])
