"""Durable queue worker: retries with exponential backoff up to a limit,
then moves the job to the human-review exception queue."""
from __future__ import annotations

import time
from typing import Any

from .aircall import AircallCall, AircallMessage
from .hubspot import PermanentError, RetryableError
from .logging_utils import get_logger
from .processor import handle_safely
from .wiring import App, build

log = get_logger(__name__)


def run_job(app: App, job: dict[str, Any]) -> Any:
    kind, payload = job["kind"], job["payload"]
    if kind == "aircall_event":
        return handle_safely(app.processor, AircallMessage(**payload["message"]))
    if kind == "research":
        return app.research.run(str(payload["deal_id"]))
    if kind == "release":  # held for the send window
        return app.outbound.release_deferred(str(payload["deal_id"]), payload["run_id"], payload["fields"])
    if kind == "aircall_call":  # call-in consent / "No texts" tag
        from .call_in import handle_call
        call = AircallCall(**payload["call"])
        out = handle_call(app.hs, app.store, app.settings, app.mapping, call)
        # No agent tag on an answered call: transcribe it a few minutes later, once the recording is ready.
        if (call.event == "call.ended" and call.answered and out.get("outcome") == "ignored"
                and app.settings.consent_review_enabled and app.settings.transcription_source != "aircall"
                and app.store.once(f"consent-review-queued:{call.call_id}")):
            app.store.enqueue("consent_review", {"call_id": call.call_id},
                              delay=app.settings.consent_review_delay_seconds)
            out = {**out, "consent_review": "scheduled"}
        return out
    if kind == "consent_review":  # transcript ready: AI checks for verbal consent
        return app.consent_review.run(str(payload["call_id"]))
    if kind == "quote_notice":  # quote-sent heads-up text
        return app.notice.release(str(payload["deal_id"]))
    raise PermanentError(f"unknown job kind {kind}")


def work_once(app: App) -> dict[str, Any] | None:
    job = app.store.claim_job()
    if not job:
        return None
    try:
        result = run_job(app, job)
        app.store.complete_job(job["id"])
        if job["kind"] == "aircall_event":
            app.store.set_event_status(job["payload"]["dedupe_key"], "processed")
        return {"job": job["id"], "result": result}
    except RetryableError as e:
        if job["attempts"] >= app.settings.max_job_attempts:
            app.store.fail_job(job["id"], str(e))
            app.store.add_exception("retries_exhausted", detail=f"job {job['id']} ({job['kind']}): {e}")
            return {"job": job["id"], "error": "retries_exhausted"}
        delay = min(2 ** job["attempts"] * 5, 900)
        app.store.retry_job(job["id"], str(e), delay)
        log.warning("job %s retry in %ss: %s", job["id"], delay, e)
        return {"job": job["id"], "retry_in": delay}
    except Exception as e:  # never lose a job silently
        app.store.fail_job(job["id"], f"{type(e).__name__}: {e}")
        app.store.add_exception("job_failed", detail=f"job {job['id']} ({job['kind']}): {type(e).__name__}")
        log.exception("job %s failed", job["id"])
        return {"job": job["id"], "error": type(e).__name__}


def main() -> None:  # pragma: no cover
    app = build()
    log.info("worker started in %s mode", app.settings.mode)
    while True:
        if work_once(app) is None:
            time.sleep(1.0)


if __name__ == "__main__":  # pragma: no cover
    main()
