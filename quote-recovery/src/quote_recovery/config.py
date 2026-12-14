"""Runtime settings (from environment) and the property mapping (from JSON).

No credential has a default. Nothing in this module prints a secret value.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .phone import normalize_phone

DEFAULT_MAPPING_PATH = Path(__file__).resolve().parents[2] / "config" / "property_mapping.json"

MODES = ("dry_run", "sandbox", "live")


def _bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _list(name: str) -> list[str]:
    raw = os.environ.get(name, "")
    return [p.strip() for p in raw.split(",") if p.strip()]


def cutoff_epoch(v: Any) -> float | None:
    """ISO date/datetime (or HubSpot epoch-ms string) -> epoch seconds. Dates are midnight UTC."""
    if v in (None, ""):
        return None
    s = str(v).strip()
    if s.isdigit():
        return int(s) / 1000.0
    try:
        from datetime import datetime, timezone
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.timestamp()
    except ValueError:
        return None


EXCLUDED_205_NUMBERS = ("+12054514294", "+12056240191")  # owner: "Do NOT use the 205 number"


@dataclass
class Settings:
    mode: str = "dry_run"
    live_mode_approved: bool = False

    hubspot_access_token: str | None = None
    hubspot_base_url: str = "https://api.hubapi.com"

    aircall_webhook_token: str | None = None
    aircall_webhook_path_secret: str | None = None
    aircall_api_id: str | None = None
    aircall_api_token: str | None = None
    approved_sms_number: str = "+18666941514"
    excluded_sms_numbers: list[str] = field(default_factory=list)

    anthropic_model: str = "claude-opus-5-5"
    anthropic_effort: str = "medium"
    extraction_enabled: bool = True

    database_path: str = "quote_recovery.sqlite3"
    test_deal_allowlist: list[str] = field(default_factory=list)
    approved_consent_form_ids: list[str] = field(default_factory=list)
    # Going forward only: deals and insured contacts created before this instant are never texted.
    go_live_cutoff: str | None = None
    consent_phone_match_window_seconds: int = 600
    insured_association_type_ids: list[str] = field(default_factory=list)

    excluded_owner_ids: list[str] = field(default_factory=list)
    exclusion_property_rules: list[dict[str, Any]] = field(default_factory=list)

    research_max_age_days: int = 7
    request_cooldown_hours: int = 72
    correlation_window_days: int = 30
    max_job_attempts: int = 5
    lock_ttl_seconds: int = 300
    # Send window (owner, 2026-12-13): 8am-8pm Eastern and 8am-8pm in the customer's possible zones.
    send_window_enabled: bool = True
    send_window_start_hour: int = 8
    send_window_end_hour: int = 20
    reminder_delay_hours: float = 48
    quote_notice_enabled: bool = True
    call_in_consent_enabled: bool = True
    no_text_tag: str = "No texts"
    yes_text_tag: str = "Texts OK"
    consent_review_enabled: bool = True
    transcription_source: str = "deepgram"
    deepgram_api_key: str | None = None
    deepgram_model: str = "nova-3"
    consent_review_min_seconds: int = 20
    consent_review_delay_seconds: int = 180
    quote_notice_max_age_hours: float = 24
    notice_reply_window_days: int = 14
    quoting_agent_trigger_url: str | None = None
    move_to_need_info_stage_on_release: bool = False
    review_task_owner_id: str | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        mode = os.environ.get("QR_MODE", "dry_run").strip()
        if mode not in MODES:
            raise ValueError(f"QR_MODE must be one of {MODES}")
        rules_raw = os.environ.get("QR_EXCLUSION_PROPERTY_RULES", "").strip()
        rules = json.loads(rules_raw) if rules_raw else [
            # Renewals are excluded by default. Scope is the New Business pipeline only,
            # so no sold-book rule is needed (owner confirmed 2026-12-13).
            {"property": "dealtype", "operator": "eq", "value": "existingbusiness"}
        ]
        s = cls(
            mode=mode,
            live_mode_approved=_bool("QR_LIVE_MODE_APPROVED"),
            hubspot_access_token=os.environ.get("HUBSPOT_ACCESS_TOKEN") or None,
            hubspot_base_url=os.environ.get("HUBSPOT_BASE_URL", "https://api.hubapi.com"),
            aircall_webhook_token=os.environ.get("AIRCALL_WEBHOOK_TOKEN") or None,
            aircall_webhook_path_secret=os.environ.get("AIRCALL_WEBHOOK_PATH_SECRET") or None,
            aircall_api_id=os.environ.get("AIRCALL_API_ID") or None,
            aircall_api_token=os.environ.get("AIRCALL_API_TOKEN") or None,
            approved_sms_number=normalize_phone(os.environ.get("QR_APPROVED_SMS_NUMBER", "+18666941514")) or "",
            # Both Aircall 205 lines (verified 2026-12-13) are excluded even if the env var is empty.
            excluded_sms_numbers=sorted({n for n in (normalize_phone(x) for x in
                                         _list("QR_EXCLUDED_SMS_NUMBERS") + list(EXCLUDED_205_NUMBERS)) if n}),
            anthropic_model=os.environ.get("QR_ANTHROPIC_MODEL", "claude-opus-5-5"),
            anthropic_effort=os.environ.get("QR_ANTHROPIC_EFFORT", "medium"),
            extraction_enabled=_bool("QR_EXTRACTION_ENABLED", True),
            database_path=os.environ.get("QR_DATABASE_PATH", "quote_recovery.sqlite3"),
            test_deal_allowlist=_list("QR_TEST_DEAL_ALLOWLIST"),
            approved_consent_form_ids=_list("QR_APPROVED_CONSENT_FORM_IDS"),
            go_live_cutoff=os.environ.get("QR_GO_LIVE_CUTOFF") or None,
            consent_phone_match_window_seconds=int(os.environ.get("QR_CONSENT_PHONE_MATCH_WINDOW_SECONDS", "600")),
            insured_association_type_ids=_list("QR_INSURED_ASSOCIATION_TYPE_IDS"),
            excluded_owner_ids=_list("QR_EXCLUDED_OWNER_IDS"),
            exclusion_property_rules=rules,
            research_max_age_days=int(os.environ.get("QR_RESEARCH_MAX_AGE_DAYS", "7")),
            request_cooldown_hours=int(os.environ.get("QR_REQUEST_COOLDOWN_HOURS", "72")),
            correlation_window_days=int(os.environ.get("QR_CORRELATION_WINDOW_DAYS", "30")),
            max_job_attempts=int(os.environ.get("QR_MAX_JOB_ATTEMPTS", "5")),
            lock_ttl_seconds=int(os.environ.get("QR_LOCK_TTL_SECONDS", "300")),
            reminder_delay_hours=float(os.environ.get("QR_REMINDER_DELAY_HOURS", "48")),
            quote_notice_enabled=os.environ.get("QR_QUOTE_NOTICE_ENABLED", "true").lower() == "true",
            call_in_consent_enabled=os.environ.get("QR_CALL_IN_CONSENT_ENABLED", "true").lower() == "true",
            no_text_tag=os.environ.get("QR_NO_TEXT_TAG", "No texts"),
            yes_text_tag=os.environ.get("QR_YES_TEXT_TAG", "Texts OK"),
            consent_review_enabled=os.environ.get("QR_CONSENT_REVIEW_ENABLED", "true").lower() == "true",
            transcription_source=os.environ.get("QR_TRANSCRIPTION_SOURCE", "deepgram"),
            deepgram_api_key=os.environ.get("DEEPGRAM_API_KEY") or None,
            deepgram_model=os.environ.get("QR_DEEPGRAM_MODEL", "nova-3"),
            consent_review_min_seconds=int(os.environ.get("QR_CONSENT_REVIEW_MIN_SECONDS", "20")),
            consent_review_delay_seconds=int(os.environ.get("QR_CONSENT_REVIEW_DELAY_SECONDS", "180")),
            quote_notice_max_age_hours=float(os.environ.get("QR_QUOTE_NOTICE_MAX_AGE_HOURS", "24")),
            notice_reply_window_days=int(os.environ.get("QR_NOTICE_REPLY_WINDOW_DAYS", "14")),
            quoting_agent_trigger_url=os.environ.get("QR_QUOTING_AGENT_TRIGGER_URL") or None,
            move_to_need_info_stage_on_release=_bool("QR_MOVE_TO_NEED_INFO_STAGE_ON_RELEASE"),
            review_task_owner_id=os.environ.get("QR_REVIEW_TASK_OWNER_ID") or None,
        )
        return s

    def production_blockers(self) -> list[str]:
        """Reasons live mode must refuse to run. Empty list means OK."""
        out: list[str] = []
        if self.mode != "live":
            return out
        if not self.live_mode_approved:
            out.append("QR_LIVE_MODE_APPROVED is not true (owner approval required)")
        if not self.send_window_enabled:
            out.append("send window disabled: texts could go out at night")
        if not self.go_live_cutoff:
            out.append("QR_GO_LIVE_CUTOFF not set: existing deals and contacts could be texted")
        elif cutoff_epoch(self.go_live_cutoff) is None:
            out.append("QR_GO_LIVE_CUTOFF is not an ISO date/time")
        if not self.hubspot_access_token:
            out.append("HUBSPOT_ACCESS_TOKEN not set")
        if not self.aircall_webhook_token:
            out.append("AIRCALL_WEBHOOK_TOKEN not set")
        if self.approved_sms_number != "+18666941514":
            out.append("approved SMS number is not +1 866-694-1514")
        return out


class Mapping:
    """Typed accessor over config/property_mapping.json."""

    def __init__(self, data: dict[str, Any]):
        self.data = data
        self.fields: dict[str, dict[str, Any]] = data["fields"]
        self.pipeline_id: str = data["pipeline_id"]
        self.monitored_stage_ids: set[str] = set(data["monitored_stage_ids"])
        self.excluded_stage_ids: dict[str, str] = dict(data["excluded_stage_ids"])
        self.quoting_queue_stage_id: str = data["quoting_queue_stage_id"]
        self.quote_sent_stage_id: str = data.get("quote_sent_stage_id", "51423832")
        self.required: list[str] = list(data["required_for_quote"])
        self.contact: dict[str, Any] = data["contact_properties"]
        self.control: dict[str, Any] = data["control_properties"]
        self.non_insured_roles: set[str] = set(data.get("non_insured_roles", []))
        self.deal_role_property: str = data.get("deal_role_property", "are_you_a_")

    @classmethod
    def load(cls, path: str | os.PathLike | None = None) -> "Mapping":
        p = Path(path) if path else Path(os.environ.get("QR_MAPPING_PATH", DEFAULT_MAPPING_PATH))
        with open(p, encoding="utf-8") as fh:
            return cls(json.load(fh))

    def prop(self, logical: str) -> str:
        return self.fields[logical]["hubspot_property"]

    def ctl(self, key: str) -> str:
        return self.control[key]["name"]

    def deal_read_properties(self, extra: list[str] | None = None) -> list[str]:
        props = {"dealname", "dealstage", "pipeline", "dealtype", "hubspot_owner_id",
                 "hs_lastmodifieddate", "closedate", "createdate", "purchasing_state", self.deal_role_property,
                 *(extra or [])}
        for f in self.fields.values():
            props.add(f["hubspot_property"])
            props.update(f.get("also_write", []))
            props.update(f.get("alternate_source_properties", {}).keys())
            props.update(f.get("side_effects", {}).keys())
        props.update(c["name"] for c in self.control.values())
        return sorted(props)

    def requestable(self, logical: str) -> bool:
        return bool(self.fields[logical].get("customer_requestable"))

    def writable_from_sms(self) -> list[str]:
        return [k for k, v in self.fields.items() if v.get("writable_from_sms")]
