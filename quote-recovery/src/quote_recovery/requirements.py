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


# Owner-approved first message (Option A, 2026-12-13). The HubSpot workflow holds the real text;
# this copy is for previews and length checks. Keep to plain GSM-7 characters.
SMS_TEMPLATE = ("Hi {first_name}, it's The Flood Insurance Guru about your flood quote. To finish it we need "
                "{summary}. Just reply to this text. Reply STOP to opt out.")


def render_sms_preview(summary: str, first_name: str = "[First name]") -> str:
    """Preview of what the HubSpot workflow will send (the workflow owns the real text)."""
    return SMS_TEMPLATE.format(summary=summary, first_name=first_name)


# Quote-sent heads-up (owner wording, 2026-12-13). Sent by the HubSpot workflow;
# the service only decides who gets it and when.
QUOTE_SENT_TEMPLATE = ("Hi {first_name}, this is Chris with The Flood Insurance Guru. Just wanted to let you know "
                       "we just sent over your flood insurance proposal, so it should be in your email. Sometimes "
                       "it can hit your spam folder, so I wanted to give you a heads up. Reply STOP to opt out.")


def render_quote_sent_preview(first_name: str = "[First name]") -> str:
    return QUOTE_SENT_TEMPLATE.format(first_name=first_name)
