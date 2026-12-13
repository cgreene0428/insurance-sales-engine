"""Deal eligibility: New Business pipeline only, monitored stages, exclusions (renewal, closed, optional rules)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .config import Mapping, Settings, cutoff_epoch


@dataclass
class Eligibility:
    ok: bool
    reason: str = ""


def _rule_matches(rule: dict[str, Any], props: dict[str, Any]) -> bool:
    v = props.get(rule["property"])
    op = rule.get("operator", "eq")
    if op == "eq":
        return str(v) == str(rule["value"])
    if op == "in":
        return str(v) in [str(x) for x in rule["values"]]
    if op == "has_value":
        return v not in (None, "")
    if op == "contains":
        return v is not None and str(rule["value"]).lower() in str(v).lower()
    raise ValueError(f"unknown exclusion operator {op}")


def exclusion_rule_properties(settings: Settings) -> list[str]:
    return [r["property"] for r in settings.exclusion_property_rules]


def deal_eligible(mapping: Mapping, settings: Settings, props: dict[str, Any]) -> Eligibility:
    if str(props.get("pipeline")) != mapping.pipeline_id:
        return Eligibility(False, "not in New Business pipeline")
    stage = str(props.get("dealstage"))
    if stage in mapping.excluded_stage_ids:
        return Eligibility(False, f"excluded stage {mapping.excluded_stage_ids[stage]}")
    if stage not in mapping.monitored_stage_ids:
        return Eligibility(False, "stage not monitored")
    if settings.go_live_cutoff:
        created = cutoff_epoch(props.get("createdate"))
        if created is None or created < cutoff_epoch(settings.go_live_cutoff):
            return Eligibility(False, "deal created before go-live cutoff")
    owner = props.get("hubspot_owner_id")
    if owner and str(owner) in settings.excluded_owner_ids:
        return Eligibility(False, "owner excluded")
    for rule in settings.exclusion_property_rules:
        if _rule_matches(rule, props):
            return Eligibility(False, f"excluded by rule on {rule['property']}")
    return Eligibility(True)
