"""Custom NeMo Guardrails actions (auto-loaded from the config directory)."""
from typing import Optional

from app.services import groundedness, injection, pii
from app.settings import get_settings
from nemoguardrails.actions import action


@action(name="contains_pii_input")
async def contains_pii_input(context: Optional[dict] = None) -> bool:
    """True when the user message contains PII (email, phone, SSN, card, IBAN)."""
    ctx = context or {}
    text = ctx.get("user_message") or ctx.get("user_input") or ctx.get("last_user_message") or ""
    return pii.has_pii(text)


@action(name="contains_prompt_injection")
async def contains_prompt_injection(context: Optional[dict] = None) -> bool:
    """True when the user message contains a direct prompt-injection pattern."""
    ctx = context or {}
    text = ctx.get("user_message") or ctx.get("user_input") or ctx.get("last_user_message") or ""
    return injection.looks_like_injection(text)


@action(name="check_groundedness")
async def check_groundedness(context: Optional[dict] = None) -> bool:
    """True when the bot answer is supported by the retrieved chunks passed as `relevant_chunks`."""
    ctx = context or {}
    return groundedness.is_grounded(
        ctx.get("bot_message", "") or "",
        ctx.get("relevant_chunks", "") or "",
        get_settings().groundedness_min_overlap,
    )
