"""Deal routing after research or after a customer reply.

Never moves a deal to Quote Ready: that stage belongs to the Quoting Agent,
after real quotes exist. A complete deal goes back to Quote Requested (the
Quoting Agent's queue) and, optionally, the Quoting Agent trigger URL is
called so the sweep runs without waiting for its schedule.
"""
from __future__ import annotations

from datetime import date
from typing import Any

import httpx

from .config import Mapping, Settings
from .logging_utils import get_logger
from .requirements import customer_summary, missing_information_values

log = get_logger(__name__)


def only_changes(props: dict[str, Any], upd: dict[str, Any]) -> dict[str, Any]:
    """Drop updates that would not change the CRM (avoids no-op writes and audit noise)."""
    def norm(v: Any) -> str:
        v = "" if v is None else str(v)
        return ";".join(sorted(v.split(";"))) if ";" in v else v
    return {k: v for k, v in upd.items() if norm(props.get(k)) != norm(v)}


def clear_blockers(mapping: Mapping, props: dict[str, Any]) -> dict[str, Any]:
    """Updates that resolve the missing-info blocker (other blockers are kept)."""
    upd = {mapping.ctl("missing_information"): "", mapping.ctl("missing_information_summary"): ""}
    if props.get(mapping.ctl("blocked_reason")) == "missing_insured_info":
        upd[mapping.ctl("blocked_reason")] = ""
    if props.get(mapping.ctl("missing_info_owner")) in ("insured", "agency_research", None, ""):
        upd[mapping.ctl("missing_info_owner")] = ""
    return upd


def missing_updates(mapping: Mapping, missing: list[str], customer_fields: list[str]) -> dict[str, Any]:
    upd = {
        mapping.ctl("missing_information"): ";".join(missing_information_values(mapping, missing)),
        mapping.ctl("missing_information_summary"): customer_summary(mapping, customer_fields or missing),
        mapping.ctl("missing_info_owner"): "insured" if customer_fields else "agency_research",
    }
    if customer_fields:
        upd[mapping.ctl("blocked_reason")] = "missing_insured_info"
    return upd


def route_complete(hs: Any, store: Any, settings: Settings, mapping: Mapping, deal_id: str,
                   props: dict[str, Any], *, source: str, message_id: str | None = None,
                   run_id: str | None = None) -> dict[str, Any]:
    """All required information present: clear blocker and return to the quoting queue."""
    upd = clear_blockers(mapping, props)
    status_prop = mapping.ctl("sms_info_request_status")
    if props.get(status_prop) not in (None, "", "suppressed"):
        upd[status_prop] = "completed"
    stage = str(props.get("dealstage"))
    if stage != mapping.quoting_queue_stage_id and stage in mapping.monitored_stage_ids:
        upd["dealstage"] = mapping.quoting_queue_stage_id
    upd = only_changes(props, upd)
    if upd:
        hs.update_deal(deal_id, upd)
    for k, v in upd.items():
        store.audit(deal_id=deal_id, prop=k, original=props.get(k), new=v, source=source,
                    review_status="applied", message_id=message_id, run_id=run_id, mode=settings.mode)
    for c in store.correlations_for_deal(deal_id):
        if c["status"] in ("open", "replied"):
            store.set_correlation_status(c["id"], "completed")
    hs.create_note(deal_id, "QUOTE RECOVERY: all required quote information is now on the deal. "
                            "Returned to Quote Requested for the Quoting Agent. "
                            f"Source: {source}. Date: {date.today().isoformat()}.")
    trigger_quoting_agent(settings, deal_id)
    return upd


def trigger_quoting_agent(settings: Settings, deal_id: str) -> None:
    """Moving to Quote Requested is enough for the scheduled sweep. If a trigger URL is
    configured (e.g. the scheduled Quoting Agent task's fire endpoint), call it - live mode only."""
    if not settings.quoting_agent_trigger_url or settings.mode != "live":
        log.info("quoting agent trigger: stage-based (deal %s)", deal_id)
        return
    try:
        httpx.post(settings.quoting_agent_trigger_url, json={"deal_id": deal_id}, timeout=10.0)
    except httpx.HTTPError as e:  # stage move already happened; the sweep will pick it up
        log.warning("quoting agent trigger failed (%s); stage-based pickup still applies", type(e).__name__)


def review_task(hs: Any, settings: Settings, deal_id: str, props: dict[str, Any], subject: str, body: str) -> str:
    owner = settings.review_task_owner_id or props.get("hubspot_owner_id")
    return hs.create_task(deal_id, subject, body, owner)
