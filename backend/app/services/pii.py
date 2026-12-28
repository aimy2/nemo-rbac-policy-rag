"""Lightweight PII detection/masking (regex based, no external models)."""
import re
from typing import Dict

_PATTERNS = {
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "credit_card": re.compile(r"\b(?:\d[ -]?){13,16}\b"),
    "phone": re.compile(r"(?<!\d)(?:\+?\d{1,3}[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]\d{3}[ .-]\d{4}(?!\d)"),
    "iban": re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"),
}


def _luhn_ok(number: str) -> bool:
    digits = [int(c) for c in number if c.isdigit()]
    if not 13 <= len(digits) <= 16:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _matches(kind: str, text: str):
    for m in _PATTERNS[kind].finditer(text):
        if kind == "credit_card" and not _luhn_ok(m.group()):
            continue
        yield m


def scan(text: str) -> Dict[str, int]:
    """Return {pii_type: count} for all detected types."""
    found: Dict[str, int] = {}
    for kind in _PATTERNS:
        n = sum(1 for _ in _matches(kind, text))
        if n:
            found[kind] = n
    return found


def has_pii(text: str) -> bool:
    return bool(scan(text))


def mask(text: str) -> str:
    for kind in _PATTERNS:
        spans = [m.span() for m in _matches(kind, text)]
        for start, end in reversed(spans):
            text = text[:start] + f"[{kind.upper()}]" + text[end:]
    return text
