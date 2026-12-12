"""Phone number normalization (US/NANP focused, E.164 output)."""
from __future__ import annotations

import hashlib
import re

_DIGITS = re.compile(r"\D+")


def normalize_phone(raw: str | None) -> str | None:
    """Return E.164 (+1XXXXXXXXXX) for NANP numbers, '+<digits>' for other
    numbers given with a leading '+', or None when the input is unusable."""
    if not raw:
        return None
    raw = str(raw).strip()
    has_plus = raw.startswith("+")
    digits = _DIGITS.sub("", raw)
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    if has_plus and 8 <= len(digits) <= 15:
        return "+" + digits
    return None


def national_digits(e164: str) -> str:
    return e164[2:] if e164.startswith("+1") else e164.lstrip("+")


def phone_hash(e164: str | None) -> str:
    """Stable non-reversible id for logs and exception records."""
    if not e164:
        return "none"
    return hashlib.sha256(("qr-phone:" + e164).encode()).hexdigest()[:16]


def mask(e164: str | None) -> str:
    if not e164:
        return "<none>"
    return "***" + e164[-4:]
