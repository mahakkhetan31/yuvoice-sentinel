"""Privacy redaction and sensitive-credential scrubbing utilities for SENTINEL."""

from __future__ import annotations

import re
from typing import Any

CARD_RE = re.compile(r"\b(?:\d{4}[- ]?){3}\d{4}\b")
AADHAAR_RE = re.compile(r"\b\d{4}[- ]?\d{4}[- ]?\d{4}\b")
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
PHONE_RE = re.compile(r"\b(?:\+91[- ]?)?[6-9]\d{9}\b")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
SECRET_KV_RE = re.compile(
    r"\b(cvv|atm\s*pin|pin|otp|password|passcode)\b(\s*(?:is|:|=)?\s*)([A-Za-z0-9!@#$%^&*_-]{3,16})",
    re.I,
)


def redact_pii(text: str) -> str:
    """Redact raw PII and authentication secrets before persistent storage or logging."""
    if not text:
        return text
    out = CARD_RE.sub("[REDACTED_CARD]", text)
    out = AADHAAR_RE.sub("[REDACTED_AADHAAR]", out)
    out = PAN_RE.sub("[REDACTED_PAN]", out)
    out = PHONE_RE.sub("[REDACTED_PHONE]", out)
    out = EMAIL_RE.sub("[REDACTED_EMAIL]", out)
    out = SECRET_KV_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED_SECRET]", out)
    return out


def redact_metadata(value: Any) -> Any:
    """Recursively redact PII strings inside structured metadata payloads before storage."""
    if isinstance(value, str):
        return redact_pii(value)
    if isinstance(value, list):
        return [redact_metadata(item) for item in value]
    if isinstance(value, dict):
        return {k: redact_metadata(v) for k, v in value.items()}
    return value
