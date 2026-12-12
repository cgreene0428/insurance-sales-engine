"""Part 2/3: research before asking the customer, then commit and (maybe) release.

Order per deal (all under the per-deal lock):
  1. read the full deal, check eligibility
  2. compute missing required fields from CRM values
  3. reuse existing research: if the Quoting Agent researched the deal recently
     (data_last_researched), providers are only asked for still-missing fields
  4. run enabled research providers; fill BLANK fields only, conflicts -> task
  5. write findings + sources note + data_last_researched
  6. re-read, recompute missing, write missing_information / summary / owner / blocker
  7. verify the commit by re-reading, mark the research run complete
  8. only then hand to outbound.release()  (or route_complete if nothing is missing)
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

import httpx

from .config import Mapping, Settings
from .eligibility import deal_eligible, exclusion_rule_properties
from .logging_utils import get_logger
from .requirements import field_value, missing_fields
from .routing import missing_updates, only_changes, review_task, route_complete
from .validation import coerce

log = get_logger(__name__)


@dataclass
class Finding:
    field: str
    value: Any
    source: str
    source_url: str = ""
    retrieved_at: float = field(default_factory=time.time)


class ResearchProvider(Protocol):
    name: str
    fields: set[str]

    def research(self, address: str, wanted: list[str]) -> list[Finding]: ...


class StaticProvider:
    """Test/demo provider returning fixed findings for an address."""

    def __init__(self, name: str, data: dict[str, dict[str, Any]], source_url: str = ""):
        self.name, self.data, self.source_url = name, data, source_url
        self.fields = {f for d in data.values() for f in d}

    def research(self, address, wanted):
        d = self.data.get(address, {})
        return [Finding(f, d[f], self.name, self.source_url) for f in wanted if f in d]


class HTTPAgentProvider:
    """Adapter for an existing approved research agent exposed over HTTPS.
    Contract: POST {address, fields} -> {"findings": [{field, value, source, source_url}]}.
    Disabled unless QR_RESEARCH_AGENT_URL is set (address leaves this service)."""

    name = "research_agent"

    def __init__(self, url: str, token: str | None, fields: set[str]):
        self.url, self.token, self.fields = url, token, fields

    def research(self, address, wanted):
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        r = httpx.post(self.url, json={"address": address, "fields": wanted}, headers=headers, timeout=60.0)
        r.raise_for_status()
        return [Finding(x["field"], x["value"], x.get("source", self.name), x.get("source_url", ""))
                for x in r.json().get("findings", []) if x.get("field") in wanted]


class FemaNfhlProvider:
    """FEMA flood zone via US Census geocoder + FEMA NFHL MapServer (public).
    Disabled unless QR_ENABLE_FEMA_RESEARCH=true because it sends the risk
    address to two federal services. FEMA hosts may be blocked by egress."""

    name = "FEMA NFHL"
    fields = {"flood_zone"}
    GEOCODER = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
    NFHL = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28/query"

    def research(self, address, wanted):
        if "flood_zone" not in wanted:
            return []
        g = httpx.get(self.GEOCODER, params={"address": address, "benchmark": "Public_AR_Current",
                                             "format": "json"}, timeout=20.0)
        g.raise_for_status()
        matches = g.json().get("result", {}).get("addressMatches", [])
        if len(matches) != 1:
            return []  # zero or ambiguous geocode: never guess
        x, y = matches[0]["coordinates"]["x"], matches[0]["coordinates"]["y"]
        q = httpx.get(self.NFHL, params={"geometry": f"{x},{y}", "geometryType": "esriGeometryPoint",
                                         "inSR": 4326, "spatialRel": "esriSpatialRelIntersects",
                                         "outFields": "FLD_ZONE", "returnGeometry": "false", "f": "json"},
                      timeout=30.0)
        q.raise_for_status()
        zones = {f["attributes"].get("FLD_ZONE") for f in q.json().get("features", [])}
        zones.discard(None)
        if len(zones) != 1:
            return []
        return [Finding("flood_zone", zones.pop(), self.name, self.NFHL)]


class ResearchService:
    def __init__(self, hs: Any, store: Any, settings: Settings, mapping: Mapping,
                 providers: list[ResearchProvider] | None = None, outbound: Any = None):
        self.hs, self.store, self.settings, self.mapping = hs, store, settings, mapping
        self.providers = providers or []
        self.outbound = outbound

    def _props(self) -> list[str]:
        return self.mapping.deal_read_properties(exclusion_rule_properties(self.settings))

    def run(self, deal_id: str) -> dict[str, Any]:
        with self.store.deal_lock(deal_id, self.settings.lock_ttl_seconds) as ok:
            if not ok:
                return {"deal_id": deal_id, "outcome": "locked"}
            return self._run_locked(deal_id)

    def _run_locked(self, deal_id: str) -> dict[str, Any]:
        m, s = self.mapping, self.settings
        run_id = self.store.start_research(deal_id)
        deal = self.hs.get_deal(deal_id, self._props())
        props = deal["properties"]
        elig = deal_eligible(m, s, props)
        if not elig.ok:
            self.store.finish_research(run_id, "skipped", [], elig.reason)
            return {"deal_id": deal_id, "run_id": run_id, "outcome": "ineligible", "reason": elig.reason}

        missing = missing_fields(m, props)
        sources: list[dict[str, Any]] = []
        writes: dict[str, Any] = {}
        conflicts: list[str] = []
        address = field_value(m, props, "street_address")
        researchable = [f for f in missing if m.fields[f].get("researchable")]
        if address and researchable:
            for p in self.providers:
                wanted = [f for f in researchable if f in p.fields and m.prop(f) not in writes]
                if not wanted:
                    continue
                try:
                    findings = p.research(address, wanted)
                except Exception as e:  # a provider failure must not block the run
                    log.warning("research provider %s failed: %s", p.name, type(e).__name__)
                    sources.append({"provider": p.name, "error": type(e).__name__})
                    continue
                for fd in findings:
                    spec = m.fields[fd.field]
                    canon, why = coerce(spec, str(fd.value), str(fd.value), date.today())
                    if canon is None:
                        sources.append({"provider": p.name, "field": fd.field, "rejected": why})
                        continue
                    current = field_value(m, props, fd.field)
                    if current not in (None, ""):
                        conflicts.append(f"{fd.field}: CRM has '{current}', {fd.source} says '{canon}'")
                        continue
                    writes[spec["hubspot_property"]] = canon
                    for extra in spec.get("also_write", []):
                        writes[extra] = canon
                    sources.append({"provider": p.name, "field": fd.field, "value": canon,
                                    "source": fd.source, "url": fd.source_url, "retrieved_at": fd.retrieved_at})
                    self.store.audit(deal_id=deal_id, prop=spec["hubspot_property"], original=None, new=canon,
                                     evidence=fd.source_url or fd.source, source=f"research:{fd.source}",
                                     review_status="applied", run_id=run_id, mode=s.mode)

        writes[m.ctl("data_last_researched")] = date.today().isoformat()
        self.hs.update_deal(deal_id, writes)
        if len(writes) > 1:
            lines = [f"- {x['field']}: {x['value']} (source: {x['source']} {x['url']})"
                     for x in sources if "value" in x]
            self.hs.create_note(deal_id, f"QUOTE RECOVERY RESEARCH {run_id}\n" + "\n".join(lines))
        if conflicts and self.store.once(f"research-conflict:{deal_id}:{sorted(conflicts)}"):
            review_task(self.hs, s, deal_id, props, "Quote recovery: research conflicts with CRM",
                        "Research found values that differ from the deal. Nothing was overwritten.\n"
                        + "\n".join(conflicts))

        # Recalculate from what is actually in the CRM now.
        props = self.hs.get_deal(deal_id, self._props())["properties"]
        missing = missing_fields(m, props)
        if not missing:
            route_complete(self.hs, self.store, s, m, deal_id, props, source="research", run_id=run_id)
            self.store.finish_research(run_id, "completed", sources, "complete")
            return {"deal_id": deal_id, "run_id": run_id, "outcome": "complete", "sources": sources}

        unknown = self.store.customer_unknown(deal_id)
        customer_fields = [f for f in missing if m.requestable(f) and f not in unknown]
        upd = only_changes(props, missing_updates(m, missing, customer_fields))
        if upd:
            self.hs.update_deal(deal_id, upd)
        for k, v in upd.items():
            self.store.audit(deal_id=deal_id, prop=k, original=props.get(k), new=v, source="research",
                             review_status="applied", run_id=run_id, mode=s.mode)
        props = self.hs.get_deal(deal_id, self._props())["properties"]
        committed = all(_same_value(props.get(k), v) for k, v in upd.items())
        if not committed:
            self.store.finish_research(run_id, "failed", sources, "commit verification failed")
            self.store.add_exception("research_commit_unverified", deal_id=deal_id, detail=run_id)
            return {"deal_id": deal_id, "run_id": run_id, "outcome": "commit_unverified"}
        self.store.finish_research(run_id, "completed", sources, "missing:" + ",".join(missing))

        result = {"deal_id": deal_id, "run_id": run_id, "outcome": "missing", "missing": missing,
                  "customer_fields": customer_fields, "sources": sources}
        if customer_fields and self.outbound is not None:
            result["release"] = self.outbound.release(deal_id, run_id, customer_fields, props)
        elif not customer_fields and self.store.once(f"agency-research:{deal_id}:{sorted(missing)}"):
            review_task(self.hs, s, deal_id, props, "Quote recovery: agency research needed",
                        "Remaining items cannot be requested from the customer: " + ", ".join(missing))
        if not customer_fields:
            result["release"] = {"released": False, "reason": "nothing customer-requestable"}
        return result


def _same_value(a: Any, b: Any) -> bool:
    a, b = (a or ""), (b or "")
    if ";" in str(a) or ";" in str(b):
        return sorted(str(a).split(";")) == sorted(str(b).split(";"))
    return str(a) == str(b)
