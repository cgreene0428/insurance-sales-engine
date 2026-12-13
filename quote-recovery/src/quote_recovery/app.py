"""HTTPS webhook endpoint for Aircall message and call events.

Deploy behind TLS (the platform's HTTPS load balancer). The handler only
authenticates, deduplicates and enqueues; all processing happens in the
worker so Aircall gets a fast 200.
"""
from __future__ import annotations

import hmac
import json
from dataclasses import asdict

from fastapi import FastAPI, HTTPException, Request

from .aircall import CALL_EVENTS, WebhookAuthError, WebhookPayloadError, parse_call, parse_message, verify_token
from .logging_utils import get_logger
from .wiring import App, build

log = get_logger(__name__)
MAX_BODY = 64 * 1024


def create_app(qr: App | None = None) -> FastAPI:
    qr = qr or build()
    api = FastAPI(title="FIG quote recovery", docs_url=None, redoc_url=None, openapi_url=None)

    @api.get("/healthz")
    def healthz() -> dict:
        return {"ok": True, "mode": qr.settings.mode}

    @api.post("/webhooks/aircall/{path_secret}")
    async def aircall_webhook(path_secret: str, request: Request) -> dict:
        expected = qr.settings.aircall_webhook_path_secret or ""
        if not expected or not hmac.compare_digest(path_secret.encode(), expected.encode()):
            raise HTTPException(status_code=404)
        raw = await request.body()
        if len(raw) > MAX_BODY:
            raise HTTPException(status_code=413)
        try:
            payload = json.loads(raw)
            verify_token(payload, qr.settings.aircall_webhook_token)
        except (json.JSONDecodeError, WebhookAuthError):
            log.warning("rejected Aircall webhook: authentication failed")
            raise HTTPException(status_code=401)
        event = payload.get("event") or payload.get("event_name")
        if event == "transcription.created":
            data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
            call_id = data.get("call_id") or (data.get("call") or {}).get("id") if isinstance(data, dict) else None
            if not call_id:
                return {"ok": True, "ignored": "unparseable"}
            key = f"transcription.created:{call_id}"
            if not qr.store.record_inbound_event(key, event):
                return {"ok": True, "duplicate": True}
            qr.store.enqueue("consent_review", {"call_id": str(call_id)})
            return {"ok": True, "queued": True}
        if event in CALL_EVENTS:
            try:
                call = parse_call(payload)
            except WebhookPayloadError:
                return {"ok": True, "ignored": "unparseable"}
            key = f"{call.event}:{call.call_id}:{','.join(sorted(call.tags))}"
            if not qr.store.record_inbound_event(key, call.event):
                return {"ok": True, "duplicate": True}
            qr.store.enqueue("aircall_call", {"call": asdict(call)})
            return {"ok": True, "queued": True}
        try:
            msg = parse_message(payload)
        except WebhookPayloadError:
            return {"ok": True, "ignored": "unparseable"}
        if msg.event not in ("message.received", "message.sent"):
            return {"ok": True, "ignored": msg.event}
        key = f"{msg.event}:{msg.message_id}"
        if not qr.store.record_inbound_event(key, msg.event):
            return {"ok": True, "duplicate": True}
        qr.store.enqueue("aircall_event", {"dedupe_key": key, "message": asdict(msg)})
        return {"ok": True, "queued": True}

    return api


def get_app() -> FastAPI:  # uvicorn factory: uvicorn quote_recovery.app:get_app --factory
    return create_app()
