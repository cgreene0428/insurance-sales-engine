"""Which quote inputs are present / missing, from current CRM values only."""
from __future__ import annotations

from typing import Any

from .config import Mapping


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "")


def field_value(mapping: Mapping, props: dict[str, Any], logical: str) -> Any:
    """Current CRM value for a logical field (primary property, then alternates)."""
    spec = mapping.fields[logical]
    v = props.get(spec["hubspot_property"])
    if not _blank(v):
        return v
    for alt_prop, value_map in spec.get("alternate_source_properties", {}).items():
        alt = props.get(alt_prop)
        if not _blank(alt):
            return value_map.get(alt, alt)
    return None


def missing_fields(mapping: Mapping, props: dict[str, Any], required: list[str] | None = None) -> list[str]:
    """Logical required fields with no CRM value, in config order."""
    req = required if required is not None else mapping.required
    return [f for f in req if _blank(field_value(mapping, props, f))]


def missing_information_values(mapping: Mapping, logical_fields: list[str]) -> list[str]:
    """API values for the existing multi-select `missing_information` property (deduped, ordered)."""
    out: list[str] = []
    for f in logical_fields:
        v = mapping.fields[f]["missing_information_value"]
        if v not in out:
            out.append(v)
    return out


def join_human(items: list[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def customer_summary(mapping: Mapping, logical_fields: list[str]) -> str:
    """Customer-friendly description. Deterministic (no AI) so it can never
    carry internal notes, carrier names, research commentary or PII."""
    phrases: list[str] = []
    for f in logical_fields:
        p = mapping.fields[f]["customer_phrase"]
        if p not in phrases:
            phrases.append(p)
    return join_human(phrases)


SMS_TEMPLATE = ("Hi, this is Flood Insurance Guru. After reviewing your quote request, we still need: "
                "{summary}. Please reply with these details or let us know if you need help. "
                "Reply STOP to opt out.")


def render_sms_preview(summary: str) -> str:
    """Preview of what the HubSpot workflow will send (the workflow owns the real text)."""
    return SMS_TEMPLATE.format(summary=summary)
