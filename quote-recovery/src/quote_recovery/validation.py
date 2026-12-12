"""Deterministic validation of AI-extracted values before any CRM write.

A value is accepted only if it (1) is an approved field, (2) has verbatim
evidence in a customer message, (3) is not hedged, (4) parses to the right
type/range, (5) maps to an allowed value for enumerated fields, and (6) is
supported by its evidence (the number / keyword is actually in the quote).
Existing CRM values are never overwritten: a different value is a conflict.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from .config import Mapping
from .requirements import field_value

HEDGES = re.compile(r"\b(about|around|approx(imately)?|roughly|maybe|probably|i think|i believe|not sure|"
                    r"unsure|guess|or so|ish|either|somewhere|close to|almost|nearly|i'?m not certain)\b|~|\?|"
                    r"\d\s+(to|or)\s+\d|\d\s+-\s+\d", re.I)
_WORD_NUMS = {"one": 1, "single": 1, "two": 2, "double": 2, "three": 3, "four": 4, "five": 5}
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september",
           "october", "november", "december"]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


@dataclass
class FieldDecision:
    field: str
    status: str                      # accept | noop | conflict | reject
    reason: str = ""
    value: Any = None                # canonical value to write
    writes: dict[str, Any] = field(default_factory=dict)
    current: Any = None
    evidence: str = ""


def _evidence_ok(evidence: str, customer_texts: list[str]) -> bool:
    ev = _norm(evidence)
    return bool(ev) and any(ev in _norm(t) for t in customer_texts)


def _enum_value(spec: dict[str, Any], value: str, evidence: str) -> tuple[str | None, str]:
    allowed = spec.get("allowed_values", [])
    canon = next((a for a in allowed if a.lower() == value.strip().lower()), None)
    if canon is None:
        # Accept a synonym in `value` too, but map it to the canonical value.
        for a, syns in spec.get("synonyms", {}).items():
            if value.strip().lower() in [s.lower() for s in syns]:
                canon = a
                break
    if canon is None:
        return None, f"'{value}' is not an allowed value"
    words = [canon.lower(), *[s.lower() for s in spec.get("synonyms", {}).get(canon, [])]]
    ev = _norm(evidence)
    if not any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", ev) for w in words):
        return None, "evidence does not name this value"
    return canon, ""


def _parse_date(value: str) -> date | None:
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def _date_supported(d: date, evidence: str) -> bool:
    ev = _norm(evidence)
    month_ok = (_MONTHS[d.month - 1] in ev or _MONTHS[d.month - 1][:3] in ev
                or re.search(rf"(?<!\d)0?{d.month}\s*[/\-.]", ev) is not None)
    day_ok = re.search(rf"(?<!\d)0?{d.day}(st|nd|rd|th)?(?!\d)", ev) is not None
    return month_ok and day_ok


def coerce(spec: dict[str, Any], value: str, evidence: str, today: date) -> tuple[Any, str]:
    """Return (canonical_value, '') or (None, reason)."""
    t = spec["type"]
    v = (value or "").strip()
    val = spec.get("validation", {})
    if t == "year_string":
        if not re.fullmatch(r"\d{4}", v):
            return None, "year must be 4 digits"
        y = int(v)
        if not (val.get("min", 1700) <= y <= today.year + val.get("max_offset_years", 1)):
            return None, "year out of range"
        if v not in evidence:
            return None, "year not present in evidence"
        return v, ""
    if t in ("number", "integer"):
        digits = v.replace(",", "")
        if not re.fullmatch(r"\d+", digits):
            return None, "not a whole number"
        n = int(digits)
        if not (val.get("min", 0) <= n <= val.get("max", 10 ** 9)):
            return None, "number out of range"
        ev = evidence.lower().replace(",", "")
        word_ok = t == "integer" and any(re.search(rf"\b{w}\b", ev) and k == n for w, k in _WORD_NUMS.items())
        if not (re.search(rf"(?<!\d){n}(?!\d)", ev) or word_ok):
            return None, "number not present in evidence"
        return n, ""
    if t in ("enumeration", "canonical_string"):
        return _enum_value(spec, v, evidence)
    if t == "date_string":
        d = _parse_date(v)
        if d is None:
            return None, "date must be YYYY-MM-DD"
        lo = today + timedelta(days=val.get("min_days_from_today", 0))
        hi = today + timedelta(days=val.get("max_days_from_today", 400))
        if not (lo <= d <= hi):
            return None, "date outside allowed window"
        if not _date_supported(d, evidence):
            return None, "date not supported by evidence"
        return d.isoformat(), ""
    if t == "string":
        if len(v) < val.get("min_length", 1):
            return None, "too short"
        if val.get("must_contain_digit") and not re.search(r"\d", v):
            return None, "must contain a number"
        if _norm(v) not in _norm(evidence):
            return None, "value not present in evidence"
        return v, ""
    return None, f"unsupported type {t}"


def _same(spec: dict[str, Any], current: Any, new: Any) -> bool:
    if spec["type"] in ("number", "integer"):
        try:
            return float(str(current).replace(",", "")) == float(new)
        except ValueError:
            return False
    if spec["type"] in ("enumeration", "canonical_string"):
        canon, _ = _enum_value(spec, str(current), str(current))
        cur = canon or str(current)
        return _norm(cur) == _norm(str(new))
    if spec["type"] == "date_string":
        for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
            try:
                return datetime.strptime(str(current).strip(), fmt).date().isoformat() == new
            except ValueError:
                continue
        return False
    return _norm(str(current)) == _norm(str(new))


def validate_extraction(mapping: Mapping, extraction: dict[str, Any], deal_props: dict[str, Any],
                        customer_texts: list[str], allowed_fields: list[str],
                        today: date | None = None) -> list[FieldDecision]:
    today = today or date.today()
    writable = set(mapping.writable_from_sms()) & set(allowed_fields)
    decisions: list[FieldDecision] = []
    seen: dict[str, Any] = {}
    for item in extraction.get("extracted_fields", []):
        f, value, ev = item.get("field"), str(item.get("value", "")), item.get("evidence", "")
        if f not in writable:
            decisions.append(FieldDecision(f, "reject", "field not approved for SMS updates", evidence=ev))
            continue
        spec = mapping.fields[f]
        if not _evidence_ok(ev, customer_texts):
            decisions.append(FieldDecision(f, "reject", "evidence is not verbatim customer text", evidence=ev))
            continue
        if not item.get("certain", False) or HEDGES.search(ev):
            decisions.append(FieldDecision(f, "reject", "uncertain or hedged answer", evidence=ev))
            continue
        canon, why = coerce(spec, value, ev, today)
        if canon is None:
            decisions.append(FieldDecision(f, "reject", why, evidence=ev))
            continue
        if f in seen and seen[f] != canon:
            decisions.append(FieldDecision(f, "conflict", "customer gave two different values", canon, evidence=ev))
            continue
        seen[f] = canon
        current = field_value(mapping, deal_props, f)
        if current not in (None, ""):
            if _same(spec, current, canon):
                decisions.append(FieldDecision(f, "noop", "matches existing value", canon, current=current, evidence=ev))
            else:
                decisions.append(FieldDecision(f, "conflict", "differs from existing CRM value", canon,
                                               current=current, evidence=ev))
            continue
        writes = {spec["hubspot_property"]: str(canon) if spec["type"] in ("year_string",) else canon}
        for extra in spec.get("also_write", []):
            writes[extra] = canon
        writes.update(spec.get("side_effects", {}))
        decisions.append(FieldDecision(f, "accept", "", canon, writes, current=None, evidence=ev))
    # A field accepted once but contradicted later in the same batch is a conflict, not a write.
    conflicted = {d.field for d in decisions if d.status == "conflict"}
    for d in decisions:
        if d.status == "accept" and d.field in conflicted:
            d.status, d.reason, d.writes = "conflict", "customer gave two different values", {}
    return decisions
