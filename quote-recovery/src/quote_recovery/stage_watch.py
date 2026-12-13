"""Reminder rule (owner, 2026-12-13): the reminder goes out only if the customer
has not replied with the information AND the deal is still in the stage it was in
when the first text was released.

HubSpot workflow branches cannot compare a deal's current stage with its stage at
an earlier moment, so this check runs here, on a schedule (every 15 minutes).
When the stage has changed, the request status is cleared, so the workflow's
"status is Released to SMS workflow" branch fails and no reminder is sent.
The workflow also requires a monitored stage, which catches moves out instantly.
"""
from __future__ import annotations

import logging
from typing import Any

from .config import Mapping, Settings

log = logging.getLogger(__name__)


def check_stage_changes(hs: Any, store: Any, mapping: Mapping, settings: Settings) -> list[dict[str, Any]]:
    status_prop = mapping.ctl("sms_info_request_status")
    id_prop = mapping.ctl("sms_info_request_id")
    stopped: list[dict[str, Any]] = []
    for corr in store.awaiting_reply_correlations():
        deal_id = corr["deal_id"]
        with store.deal_lock(deal_id, settings.lock_ttl_seconds) as ok:
            if not ok:
                continue  # another job is working on this deal; try again next run
            props = hs.get_deal(deal_id, ["dealstage", status_prop, id_prop])["properties"]
            if props.get(status_prop) != "released" or str(props.get(id_prop)) != corr["run_id"]:
                continue  # already replied, suppressed, or superseded
            stage = str(props.get("dealstage"))
            if not corr.get("release_stage") or stage == corr["release_stage"]:
                continue
            hs.update_deal(deal_id, {status_prop: ""})
            store.set_correlation_status(corr["id"], "stage_changed")
            store.audit(deal_id=deal_id, prop=status_prop, original="released", new="",
                        evidence=f"stage {corr['release_stage']} -> {stage}; reminder cancelled",
                        source="stage_watch", review_status="applied", run_id=corr["run_id"], mode=settings.mode)
            log.info("deal %s changed stage after release; reminder cancelled", deal_id)
            stopped.append({"deal_id": deal_id, "from": corr["release_stage"], "to": stage})
    return stopped
