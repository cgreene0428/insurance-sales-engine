"""Send window (owner, 2026-12-13): texts go out only between 8am and 8pm Eastern
AND between 8am and 8pm wherever the customer might be.

The local time zone comes from the property address on the deal (owner decision,
2026-12-13: the address, not the phone number). Every zone that could apply is used,
and the text waits until it is inside the window in all of them:
  - the property's state (from purchasing_state, or parsed from purchasing_address);
    states that span two zones contribute both;
  - with no usable state, the whole continental US (Eastern, Central, Mountain, Pacific).

The first text is released only when both "now" and "now + reminder delay" are
inside the window, so the 2-day reminder also lands inside it, even across a
daylight-saving change. The HubSpot workflow's 8am-8pm Eastern time window is a
second guard.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

EASTERN = "America/New_York"
CONTINENTAL = ("America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles")

# Every zone in use in each state (US Census / DOT time zone boundaries).
STATE_ZONES: dict[str, tuple[str, ...]] = {
    "AL": ("America/Chicago",), "AK": ("America/Anchorage", "America/Adak"),
    "AZ": ("America/Phoenix",), "AR": ("America/Chicago",),
    "CA": ("America/Los_Angeles",), "CO": ("America/Denver",), "CT": ("America/New_York",),
    "DE": ("America/New_York",), "DC": ("America/New_York",),
    "FL": ("America/New_York", "America/Chicago"), "GA": ("America/New_York",),
    "HI": ("Pacific/Honolulu",), "ID": ("America/Boise", "America/Los_Angeles"),
    "IL": ("America/Chicago",), "IN": ("America/New_York", "America/Chicago"),
    "IA": ("America/Chicago",), "KS": ("America/Chicago", "America/Denver"),
    "KY": ("America/New_York", "America/Chicago"), "LA": ("America/Chicago",),
    "ME": ("America/New_York",), "MD": ("America/New_York",), "MA": ("America/New_York",),
    "MI": ("America/New_York", "America/Chicago"), "MN": ("America/Chicago",),
    "MS": ("America/Chicago",), "MO": ("America/Chicago",), "MT": ("America/Denver",),
    "NE": ("America/Chicago", "America/Denver"), "NV": ("America/Los_Angeles", "America/Denver"),
    "NH": ("America/New_York",), "NJ": ("America/New_York",), "NM": ("America/Denver",),
    "NY": ("America/New_York",), "NC": ("America/New_York",),
    "ND": ("America/Chicago", "America/Denver"), "OH": ("America/New_York",),
    "OK": ("America/Chicago",), "OR": ("America/Los_Angeles", "America/Boise"),
    "PA": ("America/New_York",), "RI": ("America/New_York",), "SC": ("America/New_York",),
    "SD": ("America/Chicago", "America/Denver"), "TN": ("America/New_York", "America/Chicago"),
    "TX": ("America/Chicago", "America/Denver"), "UT": ("America/Denver",),
    "VT": ("America/New_York",), "VA": ("America/New_York",), "WA": ("America/Los_Angeles",),
    "WV": ("America/New_York",), "WI": ("America/Chicago",), "WY": ("America/Denver",),
    "PR": ("America/Puerto_Rico",), "VI": ("America/St_Thomas",), "GU": ("Pacific/Guam",),
}
STATE_NAMES = {
    "ALABAMA": "AL", "ALASKA": "AK", "ARIZONA": "AZ", "ARKANSAS": "AR", "CALIFORNIA": "CA",
    "COLORADO": "CO", "CONNECTICUT": "CT", "DELAWARE": "DE", "DISTRICT OF COLUMBIA": "DC",
    "FLORIDA": "FL", "GEORGIA": "GA", "HAWAII": "HI", "IDAHO": "ID", "ILLINOIS": "IL",
    "INDIANA": "IN", "IOWA": "IA", "KANSAS": "KS", "KENTUCKY": "KY", "LOUISIANA": "LA",
    "MAINE": "ME", "MARYLAND": "MD", "MASSACHUSETTS": "MA", "MICHIGAN": "MI", "MINNESOTA": "MN",
    "MISSISSIPPI": "MS", "MISSOURI": "MO", "MONTANA": "MT", "NEBRASKA": "NE", "NEVADA": "NV",
    "NEW HAMPSHIRE": "NH", "NEW JERSEY": "NJ", "NEW MEXICO": "NM", "NEW YORK": "NY",
    "NORTH CAROLINA": "NC", "NORTH DAKOTA": "ND", "OHIO": "OH", "OKLAHOMA": "OK", "OREGON": "OR",
    "PENNSYLVANIA": "PA", "RHODE ISLAND": "RI", "SOUTH CAROLINA": "SC", "SOUTH DAKOTA": "SD",
    "TENNESSEE": "TN", "TEXAS": "TX", "UTAH": "UT", "VERMONT": "VT", "VIRGINIA": "VA",
    "WASHINGTON": "WA", "WEST VIRGINIA": "WV", "WISCONSIN": "WI", "WYOMING": "WY",
    "PUERTO RICO": "PR",
}
_ADDR_STATE = re.compile(r"(?:,|\s)\s*([A-Z]{2})\.?\s+\d{5}(?:-\d{4})?\s*(?:,?\s*(?:USA?|UNITED STATES))?\s*$")


def state_code(state_prop: Any, address: Any) -> str | None:
    for raw in (state_prop,):
        s = str(raw or "").strip().upper().rstrip(".")
        if s in STATE_ZONES:
            return s
        if s in STATE_NAMES:
            return STATE_NAMES[s]
    m = _ADDR_STATE.search(str(address or "").strip().upper())
    if m and m.group(1) in STATE_ZONES:
        return m.group(1)
    return None


def candidate_zones(state_prop: Any, address: Any) -> tuple[str, ...]:
    zones: set[str] = {EASTERN}
    local = set(STATE_ZONES.get(state_code(state_prop, address) or "", ()))
    zones |= local if local else set(CONTINENTAL)
    return tuple(sorted(zones))


def _inside(at: datetime, zones: tuple[str, ...], start_hour: int, end_hour: int, end_margin_min: int) -> bool:
    for z in zones:
        local = at.astimezone(ZoneInfo(z))
        minutes = local.hour * 60 + local.minute
        if not (start_hour * 60 <= minutes <= end_hour * 60 - end_margin_min):
            return False
    return True


def window_open(now: datetime, zones: tuple[str, ...], *, start_hour: int = 8, end_hour: int = 20,
                reminder_delay_hours: float = 48, end_margin_min: int = 15) -> bool:
    """True when a text sent now, and its reminder sent reminder_delay_hours later, are both
    between start_hour and end_hour (minus a small processing margin) in every zone."""
    later = now + timedelta(hours=reminder_delay_hours)
    return (_inside(now, zones, start_hour, end_hour, end_margin_min)
            and _inside(later, zones, start_hour, end_hour, end_margin_min))


def next_open(now: datetime, zones: tuple[str, ...], **kw: Any) -> datetime | None:
    """First moment (5-minute steps, up to 4 days ahead) at which window_open is true."""
    t = now.astimezone(timezone.utc).replace(second=0, microsecond=0)
    t += timedelta(minutes=(5 - t.minute % 5) % 5)
    for _ in range(4 * 24 * 12):
        if window_open(t, zones, **kw):
            return t
        t += timedelta(minutes=5)
    return None
