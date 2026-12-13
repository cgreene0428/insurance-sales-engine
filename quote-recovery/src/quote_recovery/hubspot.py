"""HubSpot integration.

* ``HubSpotREST``  - real API client (private-app token), retries 429/5xx with
  backoff and honours Retry-After.
* ``FakeHubSpot``  - in-memory CRM used by tests and the dry-run demo.
* ``GuardedHubSpot`` - wraps either one and enforces the run mode:
    dry_run -> every write is recorded locally and NOT sent
    sandbox -> writes only to allow-listed test deals / contacts
    live    -> writes pass through (requires owner approval in settings)

Required private-app scopes (least privilege):
  crm.objects.deals.read, crm.objects.deals.write,
  crm.objects.contacts.read, crm.objects.contacts.write (consent suppression only),
  crm.schemas.deals.read, crm.schemas.contacts.read,
  crm.objects.notes.write / tasks write via crm.objects.deals.write association,
  (optional fallback) crm.objects.communications.read
"""
from __future__ import annotations

import copy
import time
import uuid
from typing import Any, Callable, Protocol

import httpx

from .logging_utils import get_logger

log = get_logger(__name__)

NOTE_TO_DEAL = 214
NOTE_TO_CONTACT = 202
TASK_TO_DEAL = 216


class RetryableError(Exception):
    """Transient failure: the job should be retried later."""


class PermanentError(Exception):
    """Non-retryable failure (bad request, missing permission, not found)."""


class HubSpot(Protocol):
    def get_deal(self, deal_id: str, properties: list[str]) -> dict[str, Any]: ...
    def update_deal(self, deal_id: str, properties: dict[str, Any]) -> dict[str, Any]: ...
    def search_deals(self, filter_groups: list[dict], properties: list[str], limit: int = 100) -> list[dict]: ...
    def get_deal_contacts(self, deal_id: str) -> list[dict[str, Any]]: ...
    def get_contact(self, contact_id: str, properties: list[str], history: list[str] | None = None) -> dict: ...
    def update_contact(self, contact_id: str, properties: dict[str, Any]) -> dict[str, Any]: ...
    def find_contacts_by_phone(self, e164: str) -> list[str]: ...
    def get_contact_deals(self, contact_id: str) -> list[str]: ...
    def create_note(self, deal_id: str, body: str) -> str: ...
    def create_contact_note(self, contact_id: str, body: str) -> str: ...
    def create_task(self, deal_id: str, subject: str, body: str, owner_id: str | None) -> str: ...
    def get_property(self, object_type: str, name: str) -> dict[str, Any] | None: ...


# --------------------------------------------------------------------------- REST
class HubSpotREST:
    def __init__(self, token: str, base_url: str = "https://api.hubapi.com", max_retries: int = 4,
                 client: httpx.Client | None = None, sleep: Callable[[float], None] = time.sleep):
        if not token:
            raise PermanentError("HubSpot token missing")
        self._http = client or httpx.Client(base_url=base_url, timeout=20.0,
                                            headers={"Authorization": f"Bearer {token}"})
        self.max_retries = max_retries
        self._sleep = sleep

    def _req(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        for attempt in range(self.max_retries + 1):
            try:
                r = self._http.request(method, path, **kw)
            except httpx.TransportError as e:
                if attempt >= self.max_retries:
                    raise RetryableError(f"transport error: {type(e).__name__}") from e
                self._sleep(min(2 ** attempt, 30))
                continue
            if r.status_code == 429 or r.status_code >= 500:
                if attempt >= self.max_retries:
                    raise RetryableError(f"HubSpot {r.status_code} on {method} {path}")
                retry_after = r.headers.get("Retry-After")
                delay = float(retry_after) if retry_after and retry_after.replace(".", "").isdigit() else 2 ** attempt
                self._sleep(min(delay, 30))
                continue
            if r.status_code == 404:
                raise PermanentError(f"HubSpot 404 on {method} {path}")
            if r.status_code in (401, 403):
                raise PermanentError(f"HubSpot {r.status_code}: missing permission/scope on {method} {path}")
            if r.status_code >= 400:
                raise PermanentError(f"HubSpot {r.status_code} on {method} {path}: {r.text[:300]}")
            return r.json() if r.content else {}
        raise RetryableError("unreachable")  # pragma: no cover

    def get_deal(self, deal_id, properties):
        return self._req("GET", f"/crm/v3/objects/deals/{deal_id}", params={"properties": ",".join(properties)})

    def update_deal(self, deal_id, properties):
        return self._req("PATCH", f"/crm/v3/objects/deals/{deal_id}", json={"properties": properties})

    def search_deals(self, filter_groups, properties, limit=100):
        out: list[dict] = []
        after: str | None = None
        while True:
            body: dict[str, Any] = {"filterGroups": filter_groups, "properties": properties, "limit": min(limit, 100)}
            if after:
                body["after"] = after
            res = self._req("POST", "/crm/v3/objects/deals/search", json=body)
            out.extend(res.get("results", []))
            after = (res.get("paging") or {}).get("next", {}).get("after")
            if not after or len(out) >= limit:
                return out[:limit]

    def get_deal_contacts(self, deal_id):
        res = self._req("GET", f"/crm/v4/objects/deals/{deal_id}/associations/contacts")
        return [{"id": str(r["toObjectId"]),
                 "type_ids": [str(t.get("typeId")) for t in r.get("associationTypes", [])],
                 "labels": [t.get("label") for t in r.get("associationTypes", []) if t.get("label")]}
                for r in res.get("results", [])]

    def get_contact(self, contact_id, properties, history=None):
        params = {"properties": ",".join(properties)}
        if history:
            params["propertiesWithHistory"] = ",".join(history)
        return self._req("GET", f"/crm/v3/objects/contacts/{contact_id}", params=params)

    def update_contact(self, contact_id, properties):
        return self._req("PATCH", f"/crm/v3/objects/contacts/{contact_id}", json={"properties": properties})

    def find_contacts_by_phone(self, e164):
        # hs_searchable_calculated_* hold national digits without formatting.
        digits = e164[2:] if e164.startswith("+1") else e164.lstrip("+")
        groups = [{"filters": [{"propertyName": p, "operator": "EQ", "value": digits}]}
                  for p in ("hs_searchable_calculated_phone_number", "hs_searchable_calculated_mobile_number")]
        res = self._req("POST", "/crm/v3/objects/contacts/search",
                        json={"filterGroups": groups, "properties": ["phone"], "limit": 20})
        return [str(r["id"]) for r in res.get("results", [])]

    def get_contact_deals(self, contact_id):
        res = self._req("GET", f"/crm/v4/objects/contacts/{contact_id}/associations/deals")
        return [str(r["toObjectId"]) for r in res.get("results", [])]

    def create_note(self, deal_id, body):
        res = self._req("POST", "/crm/v3/objects/notes", json={
            "properties": {"hs_note_body": body, "hs_timestamp": int(time.time() * 1000)},
            "associations": [{"to": {"id": deal_id},
                              "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": NOTE_TO_DEAL}]}]})
        return str(res.get("id"))

    def create_contact_note(self, contact_id, body):
        res = self._req("POST", "/crm/v3/objects/notes", json={
            "properties": {"hs_note_body": body, "hs_timestamp": int(time.time() * 1000)},
            "associations": [{"to": {"id": contact_id},
                              "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": NOTE_TO_CONTACT}]}]})
        return str(res.get("id"))

    def create_task(self, deal_id, subject, body, owner_id):
        props = {"hs_task_subject": subject, "hs_task_body": body, "hs_task_status": "NOT_STARTED",
                 "hs_task_priority": "HIGH", "hs_timestamp": int(time.time() * 1000)}
        if owner_id:
            props["hubspot_owner_id"] = owner_id
        res = self._req("POST", "/crm/v3/objects/tasks", json={
            "properties": props,
            "associations": [{"to": {"id": deal_id},
                              "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": TASK_TO_DEAL}]}]})
        return str(res.get("id"))

    def get_property(self, object_type, name):
        try:
            return self._req("GET", f"/crm/v3/properties/{object_type}/{name}")
        except PermanentError:
            return None

    def search_sms_communications(self, since_ms: int, limit: int = 100) -> list[dict]:
        """Fallback path: SMS engagements logged in HubSpot by the Aircall integration."""
        body = {"filterGroups": [{"filters": [
                    {"propertyName": "hs_communication_channel_type", "operator": "EQ", "value": "SMS"},
                    {"propertyName": "hs_createdate", "operator": "GT", "value": str(since_ms)}]}],
                "properties": ["hs_communication_channel_type", "hs_communication_logged_from",
                               "hs_communication_body", "hs_timestamp", "hs_createdate"],
                "sorts": [{"propertyName": "hs_createdate", "direction": "ASCENDING"}],
                "limit": min(limit, 100)}
        return self._req("POST", "/crm/v3/objects/communications/search", json=body).get("results", [])


# --------------------------------------------------------------------------- Fake
class FakeHubSpot:
    """In-memory HubSpot used by the test-suite and the dry-run demo.

    ``fail_next`` makes the next N calls raise RetryableError (scenario 10).
    ``before_read_hook`` lets a test mutate a deal between reads (scenario 14).
    """

    def __init__(self) -> None:
        self.deals: dict[str, dict[str, Any]] = {}
        self.contacts: dict[str, dict[str, Any]] = {}
        self.contact_history: dict[str, dict[str, list[dict]]] = {}
        self.deal_contacts: dict[str, list[dict]] = {}
        self.notes: list[dict] = []
        self.tasks: list[dict] = []
        self.write_log: list[tuple[str, str, dict]] = []
        self.fail_next = 0
        self.read_hooks: list[Callable[["FakeHubSpot", str], None]] = []
        self.property_defs: dict[tuple[str, str], dict] = {}

    def _maybe_fail(self) -> None:
        if self.fail_next > 0:
            self.fail_next -= 1
            raise RetryableError("simulated HubSpot 503")

    # seed helpers
    def add_deal(self, deal_id: str, props: dict[str, Any], contact_ids: list[str] | None = None) -> None:
        self.deals[deal_id] = {"id": deal_id, "properties": {**props, "hs_object_id": deal_id}}
        self.deal_contacts[deal_id] = [{"id": c, "type_ids": ["3"], "labels": []} for c in (contact_ids or [])]

    def add_contact(self, contact_id: str, props: dict[str, Any], history: dict[str, list[dict]] | None = None) -> None:
        self.contacts[contact_id] = {"id": contact_id, "properties": dict(props)}
        self.contact_history[contact_id] = history or {}

    # protocol
    def get_deal(self, deal_id, properties):
        self._maybe_fail()
        for hook in list(self.read_hooks):
            hook(self, deal_id)
        if deal_id not in self.deals:
            raise PermanentError("deal not found")
        d = copy.deepcopy(self.deals[deal_id])
        d["properties"] = {k: d["properties"].get(k) for k in set(properties) | {"hs_object_id"}}
        return d

    def update_deal(self, deal_id, properties):
        self._maybe_fail()
        self.write_log.append(("deal", deal_id, dict(properties)))
        p = self.deals[deal_id]["properties"]
        for k, v in properties.items():
            p[k] = None if v == "" else v
        p["hs_lastmodifieddate"] = str(time.time())
        return copy.deepcopy(self.deals[deal_id])

    def search_deals(self, filter_groups, properties, limit=100):
        self._maybe_fail()

        def match(props: dict, f: dict) -> bool:
            v = props.get(f["propertyName"])
            op = f["operator"]
            if op == "EQ":
                return str(v) == str(f["value"])
            if op == "IN":
                return str(v) in [str(x) for x in f["values"]]
            if op == "NEQ":
                return str(v) != str(f["value"])
            if op == "HAS_PROPERTY":
                return v not in (None, "")
            if op == "NOT_HAS_PROPERTY":
                return v in (None, "")
            if op == "GTE":
                from .config import cutoff_epoch
                got = cutoff_epoch(v)
                return got is not None and got * 1000 >= float(f["value"])
            return False

        out = []
        for d in self.deals.values():
            if any(all(match(d["properties"], f) for f in g.get("filters", [])) for g in filter_groups):
                out.append(self.get_deal(d["id"], properties))
        return out[:limit]

    def get_deal_contacts(self, deal_id):
        self._maybe_fail()
        return copy.deepcopy(self.deal_contacts.get(deal_id, []))

    def get_contact(self, contact_id, properties, history=None):
        self._maybe_fail()
        c = self.contacts[contact_id]
        out = {"id": contact_id, "properties": {k: c["properties"].get(k) for k in properties}}
        if history:
            out["propertiesWithHistory"] = {h: copy.deepcopy(self.contact_history.get(contact_id, {}).get(h, []))
                                            for h in history}
        return out

    def update_contact(self, contact_id, properties):
        self._maybe_fail()
        self.write_log.append(("contact", contact_id, dict(properties)))
        self.contacts[contact_id]["properties"].update(properties)
        hist = self.contact_history.setdefault(contact_id, {})
        for k, v in properties.items():
            hist.setdefault(k, []).insert(0, {"value": v, "timestamp": _iso_now(), "sourceType": "INTEGRATION",
                                              "sourceId": "quote-recovery"})
        return {"id": contact_id}

    def find_contacts_by_phone(self, e164):
        self._maybe_fail()
        from .phone import normalize_phone
        return [cid for cid, c in self.contacts.items()
                if e164 in (normalize_phone(c["properties"].get("phone")),
                            normalize_phone(c["properties"].get("mobilephone")))]

    def get_contact_deals(self, contact_id):
        self._maybe_fail()
        return [did for did, cs in self.deal_contacts.items() if any(c["id"] == contact_id for c in cs)]

    def create_note(self, deal_id, body):
        self._maybe_fail()
        nid = "note_" + uuid.uuid4().hex[:8]
        self.notes.append({"id": nid, "deal_id": deal_id, "body": body})
        return nid

    def create_contact_note(self, contact_id, body):
        self._maybe_fail()
        nid = "note_" + uuid.uuid4().hex[:8]
        self.notes.append({"id": nid, "contact_id": contact_id, "body": body})
        return nid

    def create_task(self, deal_id, subject, body, owner_id):
        self._maybe_fail()
        tid = "task_" + uuid.uuid4().hex[:8]
        self.tasks.append({"id": tid, "deal_id": deal_id, "subject": subject, "body": body, "owner_id": owner_id})
        return tid

    def get_property(self, object_type, name):
        return self.property_defs.get((object_type, name))


def _iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())


# --------------------------------------------------------------------------- Guard
class GuardedHubSpot:
    """Enforces dry_run / sandbox / live on every write. Reads pass through."""

    def __init__(self, inner: Any, store: Any, mode: str, deal_allowlist: list[str] | None = None,
                 contact_allowlist: list[str] | None = None):
        self.inner = inner
        self.store = store
        self.mode = mode
        self.deal_allow = set(deal_allowlist or [])
        self.contact_allow = set(contact_allowlist or [])
        # Overlay so a dry run can read its own (unsent) writes back and route consistently.
        self._overlay: dict[tuple[str, str], dict[str, Any]] = {}

    def __getattr__(self, name: str) -> Any:  # reads
        return getattr(self.inner, name)

    def _allowed(self, object_type: str, object_id: str) -> bool:
        if self.mode == "live":
            return True
        if self.mode == "sandbox":
            allow = self.deal_allow if object_type == "deal" else self.contact_allow
            return object_id in allow
        return False

    def _record(self, op: str, object_type: str, object_id: str | None, payload: Any) -> None:
        self.store.record_dry_run_write(op, object_type, object_id, payload)
        log.info("DRY-RUN (not sent) %s %s %s fields=%s", op, object_type, object_id,
                 sorted(payload.keys()) if isinstance(payload, dict) else "-")

    def get_deal(self, deal_id, properties):
        d = self.inner.get_deal(deal_id, properties)
        ov = self._overlay.get(("deal", deal_id))
        if ov:
            d = copy.deepcopy(d)
            for k, v in ov.items():
                if k in properties:
                    d["properties"][k] = None if v == "" else v
        return d

    def update_deal(self, deal_id, properties):
        if self._allowed("deal", deal_id):
            return self.inner.update_deal(deal_id, properties)
        self._record("update", "deal", deal_id, properties)
        self._overlay.setdefault(("deal", deal_id), {}).update(properties)
        return {"id": deal_id, "properties": properties, "dry_run": True}

    def update_contact(self, contact_id, properties):
        if self._allowed("contact", contact_id):
            return self.inner.update_contact(contact_id, properties)
        self._record("update", "contact", contact_id, properties)
        return {"id": contact_id, "dry_run": True}

    def create_note(self, deal_id, body):
        if self._allowed("deal", deal_id):
            return self.inner.create_note(deal_id, body)
        self._record("create_note", "deal", deal_id, {"body": body})
        return "dryrun_note"

    def create_contact_note(self, contact_id, body):
        if self._allowed("contact", contact_id):
            return self.inner.create_contact_note(contact_id, body)
        self._record("create_note", "contact", contact_id, {"body": body})
        return "dryrun_note"

    def create_task(self, deal_id, subject, body, owner_id):
        if self._allowed("deal", deal_id):
            return self.inner.create_task(deal_id, subject, body, owner_id)
        self._record("create_task", "deal", deal_id, {"subject": subject, "body": body, "owner_id": owner_id})
        return "dryrun_task"
