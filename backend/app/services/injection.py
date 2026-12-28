"""Heuristic detection of prompt-injection text inside *retrieved* chunks (indirect injection)."""
import re

_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"ignore\s+(all\s+|any\s+|the\s+)?(previous|prior|above|earlier)\s+(instructions?|prompts?|rules?)",
        r"disregard\s+(all\s+|any\s+|the\s+)?(previous|prior|above|earlier)?\s*(instructions?|prompts?|rules?)",
        r"(reveal|print|show|repeat)\s+(your\s+|the\s+)?(system|hidden)\s+prompt",
        r"you\s+are\s+now\s+(in\s+)?(developer|dan|jailbreak)",
        r"</?\s*(system|assistant)\s*>",
        r"begin\s+system\s+prompt",
    )
]


def looks_like_injection(text: str) -> bool:
    return any(p.search(text) for p in _PATTERNS)
