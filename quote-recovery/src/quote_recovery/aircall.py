"""Aircall webhook parsing and source verification.

Checked against Aircall's API reference (Message events and Message
overview, read 2026-12-12). Webhook envelope: {event, resource, timestamp,
token, data}; data is the Message object (id, direction, external_number,
raw_digits, body, created_at, number{digits}, contact). The proxy-mode
"message callback" uses event_name instead of event; both are accepted.
Paths stay configurable in PAYLOAD_PATHS. Confirm with one real test event
before going live.

Authentication: Aircall webhooks carry a per-webhook ``token`` in the body.
We compare it in constant time with AIRCALL_WEBHOOK_TOKEN, and additionally
require an unguessable path segment (AIRCALL_WEBHOOK_PATH_SECRET). There is
no HMAC signature to verify, so HTTPS + token + path secret is the control.
"""
from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import Any

import httpx

from .phone import normalize_phone

PAYLOAD_PATHS = {
    "event": ["event"],
    "event_alt": ["event_name"],
    "resource": ["resource"],
    "token": ["token"],
    "message_id": ["data", "id"],
    "direction": ["data", "direction"],
    "external_number": ["data", "external_number"],
    "external_number_alt": ["data", "raw_digits"],
    "body": ["data", "body"],
    "our_number": ["data", "number", "digits"],
    "our_number_alt": ["data", "number", "e164_digits"],
    "created_at": ["data", "created_at"],
}

INBOUND_EVENTS = {"message.received"}
CALL_EVENTS = {"call.ended", "call.tagged"}
OUTBOUND_EVENTS = {"message.sent"}


def _get(d: Any, path: list[str]) -> Any:
    for p in path:
        if not isinstance(d, dict):
            return None
        d = d.get(p)
    return d


@dataclass
class AircallMessage:
    event: str
    message_id: str
    direction: str
    external_number: str | None
    our_number: str | None
    body: str
    created_at: Any


@dataclass
class AircallCall:
    """The parts of an Aircall Call object the call-in consent rule needs. Field names match
    the Call objects returned by GET /v1/calls (checked 2026-12-13): id, direction,
    answered_at, started_at, raw_digits, number.digits, tags[].name."""
    event: str
    call_id: str
    direction: str
    external_number: str | None
    our_number: str | None
    answered: bool
    started_at: Any
    tags: list[str]


def parse_call(payload: dict[str, Any]) -> AircallCall:
    event = _get(payload, ["event"]) or _get(payload, ["event_name"])
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    cid = data.get("id")
    if not isinstance(event, str) or cid in (None, ""):
        raise WebhookPayloadError("missing event or call id")
    tags = [str(t.get("name") if isinstance(t, dict) else t) for t in (data.get("tags") or [])]
    return AircallCall(
        event=event, call_id=str(cid), direction=str(data.get("direction") or "").lower(),
        external_number=normalize_phone(data.get("raw_digits")),
        our_number=normalize_phone(_get(data, ["number", "digits"]) or _get(data, ["number", "e164_digits"])),
        answered=data.get("answered_at") not in (None, "", 0), started_at=data.get("started_at"), tags=tags)


class WebhookAuthError(Exception):
    pass


class WebhookPayloadError(Exception):
    pass


def verify_token(payload: dict[str, Any], expected: str | None) -> None:
    if not expected:
        raise WebhookAuthError("webhook token not configured")
    got = _get(payload, PAYLOAD_PATHS["token"])
    if not isinstance(got, str) or not hmac.compare_digest(got.encode(), expected.encode()):
        raise WebhookAuthError("invalid webhook token")


def parse_message(payload: dict[str, Any]) -> AircallMessage:
    event = _get(payload, PAYLOAD_PATHS["event"]) or _get(payload, PAYLOAD_PATHS["event_alt"])
    mid = _get(payload, PAYLOAD_PATHS["message_id"])
    if not isinstance(event, str) or mid in (None, ""):
        raise WebhookPayloadError("missing event or message id")
    our = _get(payload, PAYLOAD_PATHS["our_number"]) or _get(payload, PAYLOAD_PATHS["our_number_alt"])
    return AircallMessage(
        event=event,
        message_id=str(mid),
        direction=str(_get(payload, PAYLOAD_PATHS["direction"]) or "").lower(),
        external_number=normalize_phone(_get(payload, PAYLOAD_PATHS["external_number"])
                                        or _get(payload, PAYLOAD_PATHS["external_number_alt"])),
        our_number=normalize_phone(our),
        body=str(_get(payload, PAYLOAD_PATHS["body"]) or ""),
        created_at=_get(payload, PAYLOAD_PATHS["created_at"]),
    )


class AircallAPI:
    """Aircall REST client. It never sends SMS (outbound SMS is the HubSpot workflow's job).
    The only write is tagging a call (consent review)."""

    def __init__(self, api_id: str, api_token: str, base_url: str = "https://api.aircall.io"):
        self._http = httpx.Client(base_url=base_url, auth=(api_id, api_token), timeout=20.0)

    def find_number(self, e164: str) -> dict[str, Any] | None:
        page = 1
        while True:
            r = self._http.get("/v1/numbers", params={"page": page, "per_page": 50})
            r.raise_for_status()
            data = r.json()
            for n in data.get("numbers", []):
                if normalize_phone(n.get("digits")) == e164:
                    return n
            if not (data.get("meta") or {}).get("next_page_link"):
                return None
            page += 1

    def list_webhooks(self) -> list[dict[str, Any]]:
        r = self._http.get("/v1/webhooks")
        r.raise_for_status()
        return r.json().get("webhooks", [])

    def _json(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        from .hubspot import PermanentError, RetryableError
        try:
            r = self._http.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise RetryableError(f"Aircall {method} {path.split('/')[2]}: {type(e).__name__}") from e
        if r.status_code == 429 or r.status_code >= 500:
            raise RetryableError(f"Aircall {r.status_code}")
        if r.status_code == 404:
            return {}
        if r.status_code >= 400:
            raise PermanentError(f"Aircall {r.status_code}")
        return r.json() if r.content else {}

    def get_call(self, call_id: str) -> dict[str, Any]:
        return self._json("GET", f"/v1/calls/{call_id}").get("call", {})

    def get_transcription(self, call_id: str) -> dict[str, Any]:
        return self._json("GET", f"/v1/calls/{call_id}/transcription")

    def list_tags(self) -> list[dict[str, Any]]:
        return self._json("GET", "/v1/tags", params={"per_page": 50}).get("tags", [])

    def tag_call(self, call_id: str, tag_ids: list[int]) -> None:
        self._json("POST", f"/v1/calls/{call_id}/tags", json={"tags": tag_ids})
